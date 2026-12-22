"""Transaction-bound revalidation against real PostgreSQL synthetic records."""

from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.authorization import provision_role_definitions
from app.execution_revalidation import DispatcherIdentity, revalidate_and_continue
from app.models import (
    Agent,
    AgentScope,
    AuditEvent,
    Contact,
    Membership,
    MembershipRole,
    Permission,
    ProposalReview,
    Role,
    RolePermission,
    SecurityPolicy,
    SupportCase,
    User,
)
import test_security_foundation as security

db_fixture = pytest.fixture(name="db")(security.db.__wrapped__)


def make_approved(db: Session, unicode_fixture=True, final_status="APPROVED"):
    context = security.seed_context(db)
    tenant, requester_user, requester, agent, contact, case, policy = context
    provision_role_definitions(db, tenant.id)
    operator = db.scalar(
        select(Role).where(Role.tenant_id == tenant.id, Role.name == "OPERATOR")
    )
    reviewer_role = db.scalar(
        select(Role).where(Role.tenant_id == tenant.id, Role.name == "REVIEWER")
    )
    db.add(
        MembershipRole(
            tenant_id=tenant.id, membership_id=requester.id, role_id=operator.id
        )
    )
    for name in ("cases.read", "proposals.create"):
        permission = db.scalar(select(Permission).where(Permission.name == name))
        db.add(
            AgentScope(
                tenant_id=tenant.id, agent_id=agent.id, permission_id=permission.id
            )
        )
    reviewer_user = User(login="reviewer-" + uuid4().hex, password_hash="synthetic")
    dispatcher_user = User(login="dispatcher-" + uuid4().hex, password_hash="synthetic")
    db.add_all([reviewer_user, dispatcher_user])
    db.flush()
    reviewer = Membership(tenant_id=tenant.id, user_id=reviewer_user.id, team="support")
    dispatcher = Membership(
        tenant_id=tenant.id, user_id=dispatcher_user.id, team="system"
    )
    db.add_all([reviewer, dispatcher])
    db.flush()
    db.add(
        MembershipRole(
            tenant_id=tenant.id, membership_id=reviewer.id, role_id=reviewer_role.id
        )
    )
    dispatcher_role = Role(tenant_id=tenant.id, name="DISPATCHER")
    permission = db.scalar(
        select(Permission).where(Permission.name == "dispatch.execute")
    )
    if permission is None:
        permission = Permission(name="dispatch.execute")
        db.add(permission)
    db.add(dispatcher_role)
    db.flush()
    db.add_all(
        [
            MembershipRole(
                tenant_id=tenant.id,
                membership_id=dispatcher.id,
                role_id=dispatcher_role.id,
            ),
            RolePermission(
                tenant_id=tenant.id,
                role_id=dispatcher_role.id,
                permission_id=permission.id,
            ),
        ]
    )
    proposal = security.proposal_for(context)
    db.add(proposal)
    db.flush()
    snapshot = security.snapshot_for(context, proposal)
    snapshot.draft = "Réponse synthétique ☕" if unicode_fixture else "Synthetic reply"
    db.add(snapshot)
    db.flush()
    review = ProposalReview(
        tenant_id=tenant.id,
        proposal_id=proposal.id,
        reviewer_user_id=reviewer_user.id,
        reviewer_membership_id=reviewer.id,
        reviewer_membership_version=reviewer.version,
        proposal_version=proposal.version,
        decision="REJECT" if final_status == "REJECTED" else "APPROVE",
        request_key=uuid4().hex,
        request_fingerprint="synthetic",
    )
    if final_status != "PENDING":
        db.add(review)
        db.flush()
        proposal.status = final_status
        proposal.version += 1
    db.flush()
    result = {
        "tenant": tenant.id,
        "requester": requester.id,
        "requester_user": requester_user.id,
        "reviewer": reviewer.id,
        "reviewer_user": reviewer_user.id,
        "reviewer_role": reviewer_role.id,
        "dispatcher": dispatcher.id,
        "dispatcher_user": dispatcher_user.id,
        "dispatcher_role": dispatcher_role.id,
        "agent": agent.id,
        "contact": contact.id,
        "case": case.id,
        "policy": policy.id,
        "proposal": proposal.id,
        "snapshot": snapshot.id,
        "review": review.id if final_status != "PENDING" else None,
    }
    db.commit()
    return result


def identity(data):
    return DispatcherIdentity(
        data["tenant"], data["dispatcher_user"], data["dispatcher"]
    )


def test_valid_context_continues_only_inside_transaction_and_audits(db):
    data = make_approved(db)
    retained = []

    def continuation(session, view):
        assert session.in_transaction()
        assert (
            view.proposal_id == data["proposal"]
            and view.draft == "Réponse synthétique ☕"
        )
        assert view.destination == "synthetic@example.invalid"
        retained.append(view)

    assert (
        revalidate_and_continue(db, identity(data), data["proposal"], continuation)
        is None
    )
    with pytest.raises(RuntimeError, match="no longer valid"):
        _ = retained[0].draft
    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.tenant_id == data["tenant"],
            AuditEvent.reason_code == "REVALIDATION_OK",
        )
    )
    assert (
        event is not None
        and event.decision == "ALLOW"
        and event.requester_membership_id == data["requester"]
    )
    assert (
        event.reviewer_membership_id == data["reviewer"] and event.policy_revision == 1
    )
    assert "synthetic@example.invalid" not in str(
        event.safe_metadata
    ) and "Réponse" not in str(event.safe_metadata)


@pytest.mark.parametrize(
    "change,decision,reason,status",
    [
        ("contact_destination", "STALE", "CONTACT_CHANGED", "STALE"),
        ("contact_version", "STALE", "CONTACT_CHANGED", "STALE"),
        ("contact_verification", "STALE", "CONTACT_CHANGED", "STALE"),
        ("case_assignment", "STALE", "CASE_CHANGED", "STALE"),
        ("case_closed", "STALE", "CASE_CHANGED", "STALE"),
        ("requester_inactive", "DENY", "MEMBERSHIP_INACTIVE", "DENIED"),
        ("reviewer_inactive", "DENY", "REVIEWER_FORBIDDEN", "DENIED"),
        ("reviewer_role", "DENY", "REVIEWER_FORBIDDEN", "DENIED"),
        ("agent_inactive", "DENY", "AGENT_INACTIVE", "DENIED"),
        ("agent_scope", "DENY", "AGENT_SCOPE_MISSING", "DENIED"),
        ("agent_version", "STALE", "AGENT_CHANGED", "STALE"),
        ("requester_permission", "DENY", "REQUESTER_FORBIDDEN", "DENIED"),
        ("reviewer_permission", "DENY", "REVIEWER_FORBIDDEN", "DENIED"),
        ("policy_missing", "ERROR", "POLICY_UNAVAILABLE", "APPROVED"),
        ("policy_changed", "STALE", "POLICY_CHANGED", "STALE"),
    ],
)
def test_changed_authoritative_context_fails_closed(
    db, change, decision, reason, status
):
    from app.models import ActionProposal

    data = make_approved(db)
    with db.begin():
        if change == "contact_destination":
            db.get(Contact, data["contact"]).email = "changed@example.invalid"
        elif change == "contact_version":
            db.get(Contact, data["contact"]).display_name = "Changed synthetic name"
        elif change == "contact_verification":
            db.get(Contact, data["contact"]).verified = False
        elif change == "case_assignment":
            db.get(SupportCase, data["case"]).assigned_team = "other"
        elif change == "case_closed":
            db.get(SupportCase, data["case"]).status = "closed"
        elif change == "requester_inactive":
            db.get(Membership, data["requester"]).active = False
        elif change == "reviewer_inactive":
            db.get(Membership, data["reviewer"]).active = False
        elif change == "reviewer_role":
            db.delete(
                db.get(
                    MembershipRole,
                    (data["tenant"], data["reviewer"], data["reviewer_role"]),
                )
            )
        elif change == "agent_inactive":
            db.get(Agent, data["agent"]).active = False
        elif change == "agent_scope":
            permission = db.scalar(
                select(Permission).where(Permission.name == "proposals.create")
            )
            db.delete(
                db.get(AgentScope, (data["tenant"], data["agent"], permission.id))
            )
        elif change == "agent_version":
            db.get(Agent, data["agent"]).version += 1
        elif change in ("requester_permission", "reviewer_permission"):
            role_name = "OPERATOR" if change == "requester_permission" else "REVIEWER"
            permission_name = (
                "proposals.create"
                if change == "requester_permission"
                else "reviews.approve"
            )
            role = db.scalar(
                select(Role).where(
                    Role.tenant_id == data["tenant"], Role.name == role_name
                )
            )
            permission = db.scalar(
                select(Permission).where(Permission.name == permission_name)
            )
            db.delete(db.get(RolePermission, (data["tenant"], role.id, permission.id)))
        elif change in ("policy_missing", "policy_changed"):
            db.get(SecurityPolicy, data["policy"]).active = False
            if change == "policy_changed":
                db.flush()
                db.add(
                    SecurityPolicy(
                        tenant_id=data["tenant"],
                        author_membership_id=data["requester"],
                        name="synthetic revision",
                        description="synthetic",
                        revision=2,
                        active=True,
                        configuration={
                            "allowed_tools": ["read_case", "propose_reply"],
                            "require_review": True,
                        },
                    )
                )
    called = []
    result = revalidate_and_continue(
        db, identity(data), data["proposal"], lambda *_: called.append(True)
    )
    assert not called and (result.decision, result.reason) == (decision, reason)
    assert (
        db.scalar(
            select(ActionProposal.status).where(ActionProposal.id == data["proposal"])
        )
        == status
    )
    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.tenant_id == data["tenant"], AuditEvent.reason_code == reason
        )
    )
    assert event is not None and event.category == "EXECUTION"
    assert "example.invalid" not in str(event.safe_metadata)
    if change == "contact_destination":
        destinations = dict(result.changes)
        assert destinations["old_destination"] == "s***@e***"
        assert destinations["new_destination"] == "c***@e***"


@pytest.mark.parametrize("status", ["PENDING", "REJECTED"])
def test_non_approved_proposal_cannot_continue(db, status):
    data = make_approved(db, final_status=status)
    result = revalidate_and_continue(
        db,
        identity(data),
        data["proposal"],
        lambda *_: pytest.fail("must not continue"),
    )
    assert (result.decision, result.reason) == ("DENY", "NOT_APPROVED")


def test_stale_approval_cannot_be_reused(db):
    data = make_approved(db)
    with db.begin():
        db.get(Contact, data["contact"]).verified = False
    first = revalidate_and_continue(
        db,
        identity(data),
        data["proposal"],
        lambda *_: pytest.fail("must not continue"),
    )
    second = revalidate_and_continue(
        db,
        identity(data),
        data["proposal"],
        lambda *_: pytest.fail("must not continue"),
    )
    assert (first.decision, first.reason) == ("STALE", "CONTACT_CHANGED")
    assert (second.decision, second.reason) == ("DENY", "NOT_APPROVED")


def test_legacy_approval_without_review_fails_closed(db):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    connection = db.connection()
    schema = "intentlock_missing_review_" + uuid4().hex
    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0006_authorization_reasons")
    context = security.seed_context(db)
    proposal = security.proposal_for(context)
    db.add(proposal)
    db.flush()
    db.execute(
        text("""INSERT INTO proposal_snapshots
        (id,tenant_id,proposal_id,tool,operation,draft,destination,contact_version,case_version,
         membership_version,agent_version,policy_revision)
        VALUES (:id,:tenant,:proposal,'propose_reply','draft_reply','Synthetic','synthetic@example.invalid',1,1,1,1,1)"""),
        {"id": uuid4(), "tenant": context[0].id, "proposal": proposal.id},
    )
    proposal.status = "APPROVED"
    proposal.version += 1
    db.flush()
    proposal_id, tenant_id = proposal.id, context[0].id
    command.upgrade(config, "head")
    dispatcher_user = User(
        login="legacy-dispatcher-" + uuid4().hex, password_hash="synthetic"
    )
    db.add(dispatcher_user)
    db.flush()
    dispatcher = Membership(
        tenant_id=tenant_id, user_id=dispatcher_user.id, team="system"
    )
    role = Role(tenant_id=tenant_id, name="DISPATCHER")
    permission = Permission(name="dispatch.execute")
    db.add_all([dispatcher, role, permission])
    db.flush()
    db.add_all(
        [
            MembershipRole(
                tenant_id=tenant_id, membership_id=dispatcher.id, role_id=role.id
            ),
            RolePermission(
                tenant_id=tenant_id, role_id=role.id, permission_id=permission.id
            ),
        ]
    )
    actor = DispatcherIdentity(tenant_id, dispatcher_user.id, dispatcher.id)
    db.commit()
    result = revalidate_and_continue(
        db, actor, proposal_id, lambda *_: pytest.fail("must not continue")
    )
    assert (result.decision, result.reason) == ("ERROR", "SNAPSHOT_INVALID")


def test_untrusted_dispatcher_cannot_mutate_proposal(db):
    from app.models import ActionProposal

    data = make_approved(db)
    dispatcher = DispatcherIdentity(
        data["tenant"], data["requester_user"], data["requester"]
    )
    result = revalidate_and_continue(
        db, dispatcher, data["proposal"], lambda *_: pytest.fail("must not continue")
    )
    assert (result.decision, result.reason) == ("DENY", "DISPATCHER_FORBIDDEN")
    assert (
        db.scalar(
            select(ActionProposal.status).where(ActionProposal.id == data["proposal"])
        )
        == "APPROVED"
    )


def test_continuation_cannot_change_bound_context(db):
    data = make_approved(db)

    def change_contact(session, _view):
        session.get(Contact, data["contact"]).email = "changed@example.invalid"

    with pytest.raises(RuntimeError, match="context changed"):
        revalidate_and_continue(db, identity(data), data["proposal"], change_contact)
    assert db.get(Contact, data["contact"]).email == "synthetic@example.invalid"
    assert (
        db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.tenant_id == data["tenant"],
                AuditEvent.category == "EXECUTION",
            )
        )
        == 0
    )


def test_callback_cannot_commit_or_return_a_reusable_result(db):
    data = make_approved(db)
    with pytest.raises(RuntimeError, match="cannot commit"):
        revalidate_and_continue(
            db, identity(data), data["proposal"], lambda session, _: session.commit()
        )
    assert not db.in_transaction()
    with pytest.raises(ValueError, match="must not return"):
        revalidate_and_continue(
            db, identity(data), data["proposal"], lambda _, view: view
        )
    assert not db.in_transaction()
    assert (
        db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.tenant_id == data["tenant"],
                AuditEvent.category == "EXECUTION",
            )
        )
        == 0
    )


def test_callback_cannot_commit_the_underlying_connection(db):
    from app.models import Tenant

    data = make_approved(db)
    engine = db.get_bind().engine
    with pytest.raises(RuntimeError, match="cannot commit"):
        revalidate_and_continue(
            db,
            identity(data),
            data["proposal"],
            lambda session, _: session.connection().commit(),
        )
    # The fixture's synthetic rows are held by an outer transaction. A separate
    # connection must not see them if the attempted direct commit was blocked.
    with engine.connect() as other:
        assert (
            other.scalar(
                select(func.count())
                .select_from(Tenant)
                .where(Tenant.id == data["tenant"])
            )
            == 0
        )


def test_cross_tenant_dispatcher_cannot_access_or_mutate(db):
    from app.models import ActionProposal

    first = make_approved(db)
    second = make_approved(db)
    result = revalidate_and_continue(
        db,
        identity(second),
        first["proposal"],
        lambda *_: pytest.fail("must not continue"),
    )
    assert (result.decision, result.reason) == ("DENY", "OUT_OF_SCOPE")
    assert (
        db.scalar(
            select(ActionProposal.status).where(ActionProposal.id == first["proposal"])
        )
        == "APPROVED"
    )


def test_audit_failure_rolls_back_stale_transition_and_continuation(db, monkeypatch):
    from sqlalchemy import text
    from sqlalchemy.exc import SQLAlchemyError
    from app import execution_revalidation as service
    from app.models import ActionProposal

    data = make_approved(db)
    with db.begin():
        db.execute(
            text(
                "CREATE TEMP TABLE intentlock_execution_test_marker (value integer) ON COMMIT DROP"
            )
        )
        # The fixture uses a savepoint inside an outer rollback transaction, so the
        # generated temporary table remains available until that outer transaction ends.

    def fail_audit(*_args, **_kwargs):
        raise SQLAlchemyError("synthetic audit failure")

    def write_marker(session, _view):
        session.execute(text("INSERT INTO intentlock_execution_test_marker VALUES (1)"))

    monkeypatch.setattr(service, "_audit", fail_audit)
    with pytest.raises(SQLAlchemyError):
        revalidate_and_continue(db, identity(data), data["proposal"], write_marker)
    assert (
        db.scalar(
            select(ActionProposal.status).where(ActionProposal.id == data["proposal"])
        )
        == "APPROVED"
    )
    assert db.scalar(text("SELECT count(*) FROM intentlock_execution_test_marker")) == 0
    db.rollback()
    with db.begin():
        db.get(Contact, data["contact"]).verified = False
    with pytest.raises(SQLAlchemyError):
        revalidate_and_continue(
            db,
            identity(data),
            data["proposal"],
            lambda *_: pytest.fail("must not continue"),
        )
    assert (
        db.scalar(
            select(ActionProposal.status).where(ActionProposal.id == data["proposal"])
        )
        == "APPROVED"
    )
