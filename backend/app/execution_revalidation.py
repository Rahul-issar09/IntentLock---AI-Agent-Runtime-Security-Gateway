"""Transaction-bound execution revalidation; this module does not dispatch."""

from dataclasses import dataclass
from time import perf_counter_ns
from typing import Callable, Literal
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import event, func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.draft_schemas import ProposalRequest
from app.locking import lock_tenant
from app.models import (
    ActionProposal,
    Agent,
    AgentScope,
    AuditEvent,
    Contact,
    Membership,
    MembershipRole,
    Permission,
    ProposalReview,
    ProposalSnapshot,
    Role,
    RolePermission,
    SecurityPolicy,
    SupportCase,
    User,
)
from app.security_schemas import PolicyConfig


@dataclass(frozen=True)
class DispatcherIdentity:
    """Construct only from trusted server-side authentication, never model input."""

    tenant_id: UUID
    user_id: UUID
    membership_id: UUID


@dataclass(frozen=True)
class RevalidationFailure:
    decision: Literal["DENY", "STALE", "EXPIRED", "ERROR"]
    reason: str
    changes: tuple[tuple[str, str], ...] = ()


class TransactionalSnapshot:
    """Content can be read only during the guarded continuation."""

    def __init__(
        self, session: Session, proposal: ActionProposal, snapshot: ProposalSnapshot
    ):
        self._session = session
        self._transaction = session.get_transaction()
        self._valid = True
        self._proposal_id = proposal.id
        self._draft = snapshot.draft
        self._destination = snapshot.destination

    def _check(self):
        if (
            not self._valid
            or self._transaction is None
            or self._session.get_transaction() is not self._transaction
            or not self._transaction.is_active
        ):
            raise RuntimeError("Execution context is no longer valid")

    @property
    def proposal_id(self):
        self._check()
        return self._proposal_id

    @property
    def draft(self):
        self._check()
        return self._draft

    @property
    def destination(self):
        self._check()
        return self._destination

    def invalidate(self):
        self._valid = False
        self._draft = self._destination = ""


def mask_destination(value: str) -> str:
    """Mask both local part and host; never expose a full destination."""
    local, separator, host = value.partition("@")
    if not separator or not local or not host:
        return "[masked]"
    return f"{local[0]}***@{host[0]}***"


def _lock_grants(db: Session, tenant: UUID, membership_ids: list[UUID]):
    if not membership_ids:
        return {}
    assignments = db.scalars(
        select(MembershipRole)
        .where(
            MembershipRole.tenant_id == tenant,
            MembershipRole.membership_id.in_(membership_ids),
        )
        .order_by(MembershipRole.membership_id, MembershipRole.role_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ).all()
    role_ids = sorted({row.role_id for row in assignments})
    roles = (
        db.scalars(
            select(Role)
            .where(Role.tenant_id == tenant, Role.id.in_(role_ids))
            .order_by(Role.id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        ).all()
        if role_ids
        else []
    )
    role_permissions = (
        db.scalars(
            select(RolePermission)
            .where(
                RolePermission.tenant_id == tenant, RolePermission.role_id.in_(role_ids)
            )
            .order_by(RolePermission.role_id, RolePermission.permission_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        ).all()
        if role_ids
        else []
    )
    permission_ids = sorted({row.permission_id for row in role_permissions})
    permissions = (
        db.scalars(
            select(Permission)
            .where(Permission.id.in_(permission_ids))
            .order_by(Permission.id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        ).all()
        if permission_ids
        else []
    )
    names = {row.id: row.name for row in roles}
    permission_names = {row.id: row.name for row in permissions}
    grants = {}
    for member_id in membership_ids:
        member_roles = {
            item.role_id for item in assignments if item.membership_id == member_id
        }
        grants[member_id] = (
            {names[role_id] for role_id in member_roles if role_id in names},
            {
                permission_names[item.permission_id]
                for item in role_permissions
                if item.role_id in member_roles
                and item.permission_id in permission_names
            },
        )
    return grants


def _audit(
    db: Session,
    dispatcher: DispatcherIdentity,
    started: int,
    decision: str,
    reason: str,
    proposal: ActionProposal | None = None,
    review: ProposalReview | None = None,
    snapshot: ProposalSnapshot | None = None,
) -> None:
    db.add(
        AuditEvent(
            tenant_id=dispatcher.tenant_id,
            actor_membership_id=dispatcher.membership_id,
            requester_membership_id=proposal.membership_id if proposal else None,
            reviewer_membership_id=review.reviewer_membership_id if review else None,
            agent_id=proposal.agent_id if proposal else None,
            proposal_id=proposal.id if proposal else None,
            policy_id=proposal.policy_id if proposal else None,
            policy_revision=snapshot.policy_revision if snapshot else None,
            correlation_id=uuid4(),
            category="EXECUTION",
            decision=decision,
            reason_code=reason,
            duration_ms=max(1, (perf_counter_ns() - started + 999_999) // 1_000_000),
            safe_metadata={"channel": "SYSTEM", "operation": "dispatch"},
        )
    )
    db.flush()


def _bound_state(
    db: Session,
    tenant: UUID,
    member_ids: list[UUID],
    user_ids: list[UUID],
    proposal: ActionProposal,
    snapshot: ProposalSnapshot,
    review: ProposalReview,
):
    """Read locked authorization and snapshot context without emitting its contents."""
    return (
        tuple(
            db.execute(
                select(User.id, User.active)
                .where(User.id.in_(user_ids))
                .order_by(User.id)
            ).all()
        ),
        tuple(
            db.execute(
                select(
                    Membership.id,
                    Membership.user_id,
                    Membership.team,
                    Membership.active,
                    Membership.version,
                )
                .where(Membership.tenant_id == tenant, Membership.id.in_(member_ids))
                .order_by(Membership.id)
            ).all()
        ),
        _lock_grants(db, tenant, member_ids),
        db.execute(
            select(Agent.id, Agent.active, Agent.version).where(
                Agent.tenant_id == tenant, Agent.id == proposal.agent_id
            )
        ).one_or_none(),
        tuple(
            db.execute(
                select(AgentScope.permission_id, Permission.name)
                .join(Permission, Permission.id == AgentScope.permission_id)
                .where(
                    AgentScope.tenant_id == tenant,
                    AgentScope.agent_id == proposal.agent_id,
                )
                .order_by(AgentScope.permission_id)
            ).all()
        ),
        db.execute(
            select(
                SupportCase.id,
                SupportCase.contact_id,
                SupportCase.version,
                SupportCase.status,
                SupportCase.assigned_team,
                SupportCase.assigned_membership_id,
            ).where(SupportCase.tenant_id == tenant, SupportCase.id == proposal.case_id)
        ).one_or_none(),
        db.execute(
            select(
                Contact.id,
                Contact.version,
                Contact.active,
                Contact.verified,
                Contact.email,
            ).where(Contact.tenant_id == tenant, Contact.id == proposal.contact_id)
        ).one_or_none(),
        tuple(
            db.execute(
                select(
                    SecurityPolicy.id,
                    SecurityPolicy.revision,
                    SecurityPolicy.active,
                    SecurityPolicy.configuration,
                )
                .where(SecurityPolicy.tenant_id == tenant)
                .order_by(SecurityPolicy.revision)
            ).all()
        ),
        db.execute(
            select(
                ActionProposal.id,
                ActionProposal.status,
                ActionProposal.version,
                ActionProposal.expires_at,
                ActionProposal.actor_user_id,
                ActionProposal.membership_id,
                ActionProposal.agent_id,
                ActionProposal.case_id,
                ActionProposal.contact_id,
                ActionProposal.policy_id,
                ActionProposal.tool,
            ).where(
                ActionProposal.tenant_id == tenant, ActionProposal.id == proposal.id
            )
        ).one_or_none(),
        db.execute(
            select(
                ProposalSnapshot.id,
                ProposalSnapshot.draft,
                ProposalSnapshot.destination,
                ProposalSnapshot.case_version,
                ProposalSnapshot.contact_version,
                ProposalSnapshot.membership_version,
                ProposalSnapshot.agent_version,
                ProposalSnapshot.policy_revision,
                ProposalSnapshot.case_assigned_team,
                ProposalSnapshot.case_assigned_membership_id,
                ProposalSnapshot.tool,
                ProposalSnapshot.operation,
            ).where(
                ProposalSnapshot.tenant_id == tenant, ProposalSnapshot.id == snapshot.id
            )
        ).one_or_none(),
        db.execute(
            select(
                ProposalReview.id,
                ProposalReview.reviewer_user_id,
                ProposalReview.reviewer_membership_id,
                ProposalReview.reviewer_membership_version,
                ProposalReview.proposal_version,
                ProposalReview.decision,
                ProposalReview.decided_at,
            ).where(ProposalReview.tenant_id == tenant, ProposalReview.id == review.id)
        ).one_or_none(),
    )


class _ExpiredDuringContinuation(Exception):
    pass


def revalidate_and_continue(
    db: Session,
    dispatcher: DispatcherIdentity,
    proposal_id: UUID,
    continuation: Callable[[Session, TransactionalSnapshot], None],
) -> RevalidationFailure | None:
    """Run trusted transactional continuation immediately, or return a redacted failure.

    The session must be idle. The continuation must perform database work only, must not
    commit or perform external I/O, and cannot return a reusable authorization result.
    Failure to persist the required audit event raises and rolls back all mutations.
    """
    if db.in_transaction():
        raise ValueError("An idle session is required")
    started = perf_counter_ns()
    outcome = None
    with db.begin():
        if not lock_tenant(db, dispatcher.tenant_id):
            return RevalidationFailure("DENY", "DISPATCHER_FORBIDDEN")
        # The first read only discovers immutable identifiers. Nothing is returned or
        # mutated before dispatcher authorization is checked under locks.
        initial = db.scalar(
            select(ActionProposal).where(
                ActionProposal.tenant_id == dispatcher.tenant_id,
                ActionProposal.id == proposal_id,
            )
        )
        initial_review = (
            db.scalar(
                select(ProposalReview).where(
                    ProposalReview.tenant_id == dispatcher.tenant_id,
                    ProposalReview.proposal_id == proposal_id,
                )
            )
            if initial
            else None
        )
        member_ids = {dispatcher.membership_id}
        user_ids = {dispatcher.user_id}
        if initial:
            member_ids.add(initial.membership_id)
            user_ids.add(initial.actor_user_id)
        if initial_review:
            member_ids.add(initial_review.reviewer_membership_id)
            user_ids.add(initial_review.reviewer_user_id)
        users = {
            row.id: row
            for row in db.scalars(
                select(User)
                .where(User.id.in_(sorted(user_ids)))
                .order_by(User.id)
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
        }
        members = {
            row.id: row
            for row in db.scalars(
                select(Membership)
                .where(
                    Membership.tenant_id == dispatcher.tenant_id,
                    Membership.id.in_(sorted(member_ids)),
                )
                .order_by(Membership.id)
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
        }
        grants = _lock_grants(db, dispatcher.tenant_id, sorted(member_ids))
        actor, actor_user = (
            members.get(dispatcher.membership_id),
            users.get(dispatcher.user_id),
        )
        actor_roles, actor_permissions = grants.get(
            dispatcher.membership_id, (set(), set())
        )
        if (
            actor is None
            or actor_user is None
            or actor.user_id != dispatcher.user_id
            or not actor.active
            or not actor_user.active
            or "DISPATCHER" not in actor_roles
            or "dispatch.execute" not in actor_permissions
        ):
            # An unverified tenant/member cannot safely be attributed to a tenant audit row.
            if actor is not None and actor.user_id == dispatcher.user_id:
                _audit(db, dispatcher, started, "DENY", "DISPATCHER_FORBIDDEN")
            return RevalidationFailure("DENY", "DISPATCHER_FORBIDDEN")
        proposal = db.scalar(
            select(ActionProposal)
            .where(
                ActionProposal.tenant_id == dispatcher.tenant_id,
                ActionProposal.id == proposal_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if proposal is None:
            _audit(db, dispatcher, started, "DENY", "OUT_OF_SCOPE")
            return RevalidationFailure("DENY", "OUT_OF_SCOPE")
        review = db.scalar(
            select(ProposalReview)
            .where(
                ProposalReview.tenant_id == dispatcher.tenant_id,
                ProposalReview.proposal_id == proposal.id,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        snapshot = db.scalar(
            select(ProposalSnapshot)
            .where(
                ProposalSnapshot.tenant_id == dispatcher.tenant_id,
                ProposalSnapshot.proposal_id == proposal.id,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if proposal.status != "APPROVED":
            _audit(
                db,
                dispatcher,
                started,
                "DENY",
                "NOT_APPROVED",
                proposal,
                review,
                snapshot,
            )
            return RevalidationFailure("DENY", "NOT_APPROVED")
        if (
            snapshot is None
            or review is None
            or review.decision != "APPROVE"
            or review.proposal_version + 1 != proposal.version
            or review.reviewer_user_id == proposal.actor_user_id
            or review.reviewer_membership_id not in members
            or not (proposal.created_at <= review.decided_at < proposal.expires_at)
        ):
            _audit(
                db,
                dispatcher,
                started,
                "ERROR",
                "SNAPSHOT_INVALID",
                proposal,
                review,
                snapshot,
            )
            return RevalidationFailure("ERROR", "SNAPSHOT_INVALID")
        agent = db.scalar(
            select(Agent)
            .where(
                Agent.tenant_id == dispatcher.tenant_id, Agent.id == proposal.agent_id
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        scopes = db.scalars(
            select(AgentScope)
            .where(
                AgentScope.tenant_id == dispatcher.tenant_id,
                AgentScope.agent_id == proposal.agent_id,
            )
            .order_by(AgentScope.permission_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        ).all()
        scope_ids = [row.permission_id for row in scopes]
        scope_names = (
            set(
                db.scalars(
                    select(Permission.name)
                    .where(Permission.id.in_(scope_ids))
                    .with_for_update(read=True)
                )
            )
            if scope_ids
            else set()
        )
        case = db.scalar(
            select(SupportCase)
            .where(
                SupportCase.tenant_id == dispatcher.tenant_id,
                SupportCase.id == proposal.case_id,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        contact = db.scalar(
            select(Contact)
            .where(
                Contact.tenant_id == dispatcher.tenant_id,
                Contact.id == proposal.contact_id,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        policy_query = (
            select(SecurityPolicy)
            .where(SecurityPolicy.tenant_id == dispatcher.tenant_id)
            .order_by(SecurityPolicy.revision)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        # A locking SELECT at READ COMMITTED can wait for an old policy update
        # without seeing a concurrently inserted replacement in its first snapshot.
        # Repeat after locks to observe and lock the committed active revision.
        db.scalars(policy_query).all()
        policies = db.scalars(policy_query).all()
        now = db.scalar(select(func.clock_timestamp()))

        def fail(decision, reason, changes=(), transition=None):
            if transition == "STALE":
                try:
                    with db.begin_nested():
                        proposal.status = transition
                        proposal.version += 1
                        db.flush()
                except DBAPIError as exc:
                    db.expire(proposal)
                    if (
                        getattr(exc.orig, "sqlstate", None) == "P0001"
                        and proposal.status == "APPROVED"
                        and db.scalar(select(func.clock_timestamp()))
                        >= proposal.expires_at
                    ):
                        return fail("EXPIRED", "EXPIRED", transition="EXPIRED")
                    raise
            elif transition:
                proposal.status = transition
                proposal.version += 1
            _audit(
                db,
                dispatcher,
                started,
                "DENY" if decision in ("DENY", "STALE", "EXPIRED") else "ERROR",
                reason,
                proposal,
                review,
                snapshot,
            )
            return RevalidationFailure(decision, reason, tuple(changes))

        if now >= proposal.expires_at:
            return fail("EXPIRED", "EXPIRED", transition="EXPIRED")
        requester = members.get(proposal.membership_id)
        requester_user = users.get(proposal.actor_user_id)
        if (
            requester is None
            or requester_user is None
            or requester.user_id != proposal.actor_user_id
            or not requester.active
            or not requester_user.active
        ):
            return fail("DENY", "MEMBERSHIP_INACTIVE", transition="DENIED")
        _, requester_permissions = grants.get(requester.id, (set(), set()))
        if requester.version != snapshot.membership_version or not {
            "cases.read",
            "proposals.create",
        }.issubset(requester_permissions):
            return fail(
                "DENY",
                "REQUESTER_FORBIDDEN",
                (("requester_authority", "changed"),),
                "DENIED",
            )
        reviewer = members.get(review.reviewer_membership_id)
        reviewer_user = users.get(review.reviewer_user_id)
        reviewer_roles, reviewer_permissions = grants.get(
            review.reviewer_membership_id, (set(), set())
        )
        if (
            reviewer is None
            or reviewer_user is None
            or reviewer.user_id != review.reviewer_user_id
            or not reviewer.active
            or not reviewer_user.active
            or reviewer.version != review.reviewer_membership_version
            or "REVIEWER" not in reviewer_roles
            or "reviews.approve" not in reviewer_permissions
        ):
            return fail(
                "DENY",
                "REVIEWER_FORBIDDEN",
                (("reviewer_authority", "changed"),),
                "DENIED",
            )
        if agent is None or not agent.active:
            return fail(
                "DENY",
                "AGENT_INACTIVE",
                (("agent", "inactive or unavailable"),),
                "DENIED",
            )
        if agent.version != snapshot.agent_version:
            return fail(
                "STALE", "AGENT_CHANGED", (("agent", "version changed"),), "STALE"
            )
        if not {"cases.read", "proposals.create"}.issubset(scope_names):
            return fail(
                "DENY", "AGENT_SCOPE_MISSING", (("agent_scope", "changed"),), "DENIED"
            )
        if case is None or contact is None or case.contact_id != proposal.contact_id:
            return fail("ERROR", "SNAPSHOT_INVALID")
        active = [policy for policy in policies if policy.active]
        if len(active) != 1:
            return fail("ERROR", "POLICY_UNAVAILABLE")
        try:
            config = PolicyConfig.model_validate(active[0].configuration)
        except ValidationError:
            return fail("ERROR", "POLICY_UNAVAILABLE")
        if (
            active[0].id != proposal.policy_id
            or active[0].revision != snapshot.policy_revision
            or "propose_reply" not in config.allowed_tools
        ):
            return fail(
                "STALE",
                "POLICY_CHANGED",
                (("policy", "revision or allowed operation changed"),),
                "STALE",
            )
        if (
            contact.version != snapshot.contact_version
            or not contact.active
            or not contact.verified
            or contact.email != snapshot.destination
        ):
            return fail(
                "STALE",
                "CONTACT_CHANGED",
                (
                    ("old_destination", mask_destination(snapshot.destination)),
                    ("new_destination", mask_destination(contact.email)),
                    ("contact", "version or verification changed"),
                ),
                "STALE",
            )
        if (
            case.version != snapshot.case_version
            or case.status != "open"
            or case.assigned_team != requester.team
            or (
                case.assigned_membership_id is not None
                and case.assigned_membership_id != requester.id
            )
            or (
                snapshot.case_assigned_team is not None
                and (case.assigned_team, case.assigned_membership_id)
                != (snapshot.case_assigned_team, snapshot.case_assigned_membership_id)
            )
        ):
            assignment = (
                "unknown for legacy snapshot"
                if snapshot.case_assigned_team is None
                else (
                    "changed"
                    if (case.assigned_team, case.assigned_membership_id)
                    != (
                        snapshot.case_assigned_team,
                        snapshot.case_assigned_membership_id,
                    )
                    else "unchanged"
                )
            )
            return fail(
                "STALE",
                "CASE_CHANGED",
                (
                    ("case", "version, status or scope changed"),
                    ("assignment", assignment),
                ),
                "STALE",
            )
        try:
            ProposalRequest(case_id=case.id, draft=snapshot.draft)
        except ValidationError:
            return fail("ERROR", "SNAPSHOT_INVALID")
        if (
            snapshot.tool != proposal.tool
            or proposal.tool != "propose_reply"
            or snapshot.operation not in ("draft_reply", "propose_reply")
            or "PRIVATE_TEST_42" in snapshot.draft
        ):
            return fail("ERROR", "SNAPSHOT_INVALID")
        # A continuation is trusted internal code, limited to transactional SQL. Guard
        # against accidental commit and invalidate the snapshot view on return.
        view = TransactionalSnapshot(db, proposal, snapshot)
        before_continuation = _bound_state(
            db,
            dispatcher.tenant_id,
            sorted(member_ids),
            sorted(user_ids),
            proposal,
            snapshot,
            review,
        )

        def prevent_commit(*_args, **_kwargs):
            raise RuntimeError("Continuation cannot commit the transaction")

        try:
            try:
                with db.begin_nested():
                    connection = db.connection()
                    event.listen(db, "before_commit", prevent_commit)
                    event.listen(connection, "commit", prevent_commit)
                    try:
                        if continuation(db, view) is not None:
                            raise ValueError(
                                "Continuation must not return a reusable result"
                            )
                        db.flush()
                    finally:
                        event.remove(db, "before_commit", prevent_commit)
                        event.remove(connection, "commit", prevent_commit)
                    if (
                        _bound_state(
                            db,
                            dispatcher.tenant_id,
                            sorted(member_ids),
                            sorted(user_ids),
                            proposal,
                            snapshot,
                            review,
                        )
                        != before_continuation
                    ):
                        raise RuntimeError(
                            "Execution context changed during continuation"
                        )
                    _audit(
                        db,
                        dispatcher,
                        started,
                        "ALLOW",
                        "REVALIDATION_OK",
                        proposal,
                        review,
                        snapshot,
                    )
                    if db.scalar(select(func.clock_timestamp())) >= proposal.expires_at:
                        raise _ExpiredDuringContinuation()
            except _ExpiredDuringContinuation:
                db.refresh(proposal)
                outcome = fail("EXPIRED", "EXPIRED", transition="EXPIRED")
        finally:
            view.invalidate()
    return outcome
