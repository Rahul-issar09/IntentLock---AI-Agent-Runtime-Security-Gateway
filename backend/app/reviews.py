"""Independent human review; approval never dispatches a message."""

import hashlib
import hmac
import json
import logging
import re
from time import perf_counter_ns
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session

from app import auth
from app.authorization import Principal, grants, principal_from_request
from app.database import get_db
from app.locking import lock_tenant
from app.models import (
    ActionProposal,
    Agent,
    AuditEvent,
    Contact,
    Membership,
    ProposalReview,
    ProposalSnapshot,
    SecurityPolicy,
    SupportCase,
    User,
)
from app.proposals import check_csrf
from app.review_authorization import ReviewTarget, reviewer_denial
from app.review_schemas import (
    ReviewDecisionInput,
    ReviewDecisionResult,
    ReviewDetail,
    ReviewPage,
    ReviewSummary,
)

router = APIRouter(prefix="/api/v1/reviews", tags=["reviews"])
logger = logging.getLogger("intentlock.reviews")


def audit(
    db: Session,
    principal: Principal,
    reason: str,
    decision: str,
    started: int,
    proposal: ActionProposal | None = None,
) -> None:
    db.add(
        AuditEvent(
            tenant_id=principal.tenant_id,
            actor_membership_id=principal.membership_id,
            proposal_id=proposal.id if proposal is not None else None,
            policy_id=proposal.policy_id if proposal is not None else None,
            correlation_id=uuid4(),
            category="APPROVAL",
            decision=decision,
            reason_code=reason,
            duration_ms=max(1, (perf_counter_ns() - started + 999_999) // 1_000_000),
            safe_metadata={"channel": "REST", "operation": "review"},
        )
    )


def deny(
    db: Session,
    principal: Principal,
    reason: str,
    started: int,
    proposal: ActionProposal | None = None,
) -> None:
    audit(db, principal, reason, "DENY", started, proposal)
    db.commit()
    raise HTTPException(
        status_code=404 if reason == "OUT_OF_SCOPE" else 403,
        detail="Review unavailable",
    )


def fresh_principal(db: Session, original: Principal, member: Membership) -> Principal:
    roles, permissions = grants(db, member)
    return Principal(
        original.user_id,
        member.tenant_id,
        member.id,
        member.team,
        member.version,
        roles,
        permissions,
    )


def eligible(principal: Principal, permission: str) -> bool:
    return "REVIEWER" in principal.roles and permission in principal.permissions


def scoped_proposal(
    db: Session, principal: Principal, proposal_id: UUID, *, lock=False
):
    statement = select(ActionProposal).where(
        ActionProposal.tenant_id == principal.tenant_id,
        ActionProposal.id == proposal_id,
    )
    return db.scalar(statement.with_for_update() if lock else statement)


def seconds_left(expiry, now):
    return max(0, int((expiry - now).total_seconds()))


def is_expired(now, expiry):
    return now >= expiry


def summary(proposal, case, requester, now):
    status = (
        "EXPIRED"
        if proposal.status == "PENDING" and now >= proposal.expires_at
        else proposal.status
    )
    return ReviewSummary(
        proposal_id=proposal.id,
        case_reference=case.reference,
        requester=requester.login,
        expires_at=proposal.expires_at,
        status=status,
        version=proposal.version,
        seconds_remaining=seconds_left(proposal.expires_at, now),
    )


@router.get("", response_model=ReviewPage)
def list_reviews(
    request: Request,
    response: Response,
    limit: int = Query(default=25, ge=1, le=100),
    cursor: UUID | None = None,
    principal: Principal = Depends(principal_from_request),
    db: Session = Depends(get_db),
):
    started = perf_counter_ns()
    try:
        if not eligible(principal, "reviews.read"):
            deny(db, principal, "REVIEWER_FORBIDDEN", started)
        now = db.scalar(select(func.clock_timestamp()))
        filters = (
            ActionProposal.tenant_id == principal.tenant_id,
            ActionProposal.actor_user_id != principal.user_id,
            ActionProposal.status == "PENDING",
            ActionProposal.expires_at > now,
        )
        count = db.scalar(
            select(func.count()).select_from(ActionProposal).where(*filters)
        )
        statement = (
            select(ActionProposal, SupportCase, User)
            .join(
                SupportCase,
                (SupportCase.tenant_id == ActionProposal.tenant_id)
                & (SupportCase.id == ActionProposal.case_id),
            )
            .join(User, User.id == ActionProposal.actor_user_id)
            .where(*filters)
            .order_by(ActionProposal.id)
            .limit(limit + 1)
        )
        if cursor is not None:
            statement = statement.where(ActionProposal.id > cursor)
        rows = db.execute(statement).all()
        items = [
            summary(proposal, case, requester, now)
            for proposal, case, requester in rows[:limit]
        ]
        audit(db, principal, "READ_OK", "ALLOW", started)
        db.commit()
        response.headers["Cache-Control"] = "no-store"
        return ReviewPage(
            items=items,
            next_cursor=items[-1].proposal_id if len(rows) > limit else None,
            pending_count=count,
        )
    except SQLAlchemyError:
        db.rollback()
        logger.warning("review_service_unavailable")
        raise HTTPException(status_code=503, detail="Review unavailable") from None


@router.get("/{proposal_id}", response_model=ReviewDetail)
def review_detail(
    proposal_id: UUID,
    request: Request,
    response: Response,
    principal: Principal = Depends(principal_from_request),
    db: Session = Depends(get_db),
):
    started = perf_counter_ns()
    try:
        if not eligible(principal, "reviews.read"):
            deny(db, principal, "REVIEWER_FORBIDDEN", started)
        proposal = scoped_proposal(db, principal, proposal_id)
        target = (
            ReviewTarget(proposal.tenant_id, proposal.actor_user_id)
            if proposal
            else None
        )
        reason = reviewer_denial(principal, target, "read", active=True)
        if reason:
            deny(db, principal, reason, started, proposal)
        snapshot = db.scalar(
            select(ProposalSnapshot).where(
                ProposalSnapshot.tenant_id == principal.tenant_id,
                ProposalSnapshot.proposal_id == proposal.id,
            )
        )
        case, requester, agent = (
            db.get(SupportCase, proposal.case_id),
            db.get(User, proposal.actor_user_id),
            db.get(Agent, proposal.agent_id),
        )
        if snapshot is None or case is None or requester is None or agent is None:
            raise SQLAlchemyError("Review context unavailable")
        now = db.scalar(select(func.clock_timestamp()))
        result = ReviewDetail(
            **summary(proposal, case, requester, now).model_dump(),
            agent=agent.name,
            destination=snapshot.destination,
            draft=snapshot.draft,
            policy_revision=snapshot.policy_revision,
            created_at=proposal.created_at,
            explanation="Independent human review is required. Approval does not send a message.",
        )
        audit(db, principal, "READ_OK", "ALLOW", started, proposal)
        db.commit()
        response.headers["Cache-Control"] = "no-store"
        return result
    except SQLAlchemyError:
        db.rollback()
        logger.warning("review_service_unavailable")
        raise HTTPException(status_code=503, detail="Review unavailable") from None


@router.post("/{proposal_id}/decision", response_model=ReviewDecisionResult)
def decide_review(
    proposal_id: UUID,
    data: ReviewDecisionInput,
    request: Request,
    response: Response,
    principal: Principal = Depends(principal_from_request),
    db: Session = Depends(get_db),
):
    started = perf_counter_ns()
    try:
        check_csrf(request)
    except HTTPException as exc:
        if exc.status_code == 403:
            try:
                audit(db, principal, "AUTH_FAILED", "DENY", started)
                db.commit()
            except SQLAlchemyError:
                db.rollback()
                logger.warning("review_service_unavailable")
                raise HTTPException(
                    status_code=503, detail="Review unavailable"
                ) from None
        raise
    key = request.headers.get("idempotency-key", "")
    if not re.fullmatch(r"[A-Za-z0-9._~-]{1,128}", key):
        raise HTTPException(status_code=422, detail="Invalid request")
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "proposal_id": str(proposal_id),
                "decision": data.decision,
                "expected_version": data.expected_version,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    try:
        # Lock order: tenant gate, reviewer membership, proposal, then case/contact/policy.
        if not lock_tenant(db, principal.tenant_id):
            raise SQLAlchemyError("Tenant unavailable")
        member = db.scalar(
            select(Membership)
            .where(
                Membership.tenant_id == principal.tenant_id,
                Membership.id == principal.membership_id,
                Membership.user_id == principal.user_id,
            )
            .with_for_update()
        )
        if member is None:
            deny(db, principal, "MEMBERSHIP_INACTIVE", started)
        proposal = scoped_proposal(db, principal, proposal_id, lock=True)
        db.expire_all()
        current = auth.resolve(db, request.cookies.get(auth.COOKIE))
        if (
            not auth.valid(current)
            or current[1].id != principal.user_id
            or current[2].id != member.id
        ):
            deny(db, principal, "MEMBERSHIP_INACTIVE", started)
        principal = fresh_principal(db, principal, member)
        target = (
            ReviewTarget(proposal.tenant_id, proposal.actor_user_id)
            if proposal
            else None
        )
        reason = reviewer_denial(principal, target, data.decision, active=member.active)
        if reason:
            deny(db, principal, reason, started, proposal)
        previous = db.scalar(
            select(ProposalReview).where(
                ProposalReview.tenant_id == principal.tenant_id,
                ProposalReview.reviewer_user_id == principal.user_id,
                ProposalReview.request_key == key,
            )
        )
        if previous is not None:
            if not hmac.compare_digest(previous.request_fingerprint, fingerprint):
                audit(db, principal, "INVALID_SCHEMA", "DENY", started, proposal)
                db.commit()
                raise HTTPException(status_code=409, detail="Request conflict")
            result = ReviewDecisionResult(
                proposal_id=proposal.id,
                status=proposal.status,
                decision=previous.decision.lower(),
                version=proposal.version,
                decided_at=previous.decided_at,
            )
            audit(
                db,
                principal,
                "HUMAN_APPROVED"
                if previous.decision == "APPROVE"
                else "HUMAN_REJECTED",
                "ALLOW" if previous.decision == "APPROVE" else "REJECT",
                started,
                proposal,
            )
            db.commit()
            response.headers["Cache-Control"] = "no-store"
            return result
        now = db.scalar(select(func.clock_timestamp()))
        if proposal.status == "EXPIRED" or (
            proposal.status == "PENDING" and is_expired(now, proposal.expires_at)
        ):
            if proposal.status == "PENDING":
                proposal.status = "EXPIRED"
                proposal.version += 1
            audit(db, principal, "EXPIRED", "DENY", started, proposal)
            db.commit()
            raise HTTPException(status_code=410, detail="Review expired")
        if proposal.status != "PENDING" or proposal.version != data.expected_version:
            audit(db, principal, "INVALID_SCHEMA", "DENY", started, proposal)
            db.commit()
            raise HTTPException(status_code=409, detail="Review conflict")
        snapshot = db.scalar(
            select(ProposalSnapshot).where(
                ProposalSnapshot.tenant_id == principal.tenant_id,
                ProposalSnapshot.proposal_id == proposal.id,
            )
        )
        case = db.scalar(
            select(SupportCase)
            .where(
                SupportCase.tenant_id == principal.tenant_id,
                SupportCase.id == proposal.case_id,
            )
            .with_for_update()
        )
        contact = db.scalar(
            select(Contact)
            .where(
                Contact.tenant_id == principal.tenant_id,
                Contact.id == proposal.contact_id,
            )
            .with_for_update()
        )
        policy = db.scalar(
            select(SecurityPolicy)
            .where(
                SecurityPolicy.tenant_id == principal.tenant_id,
                SecurityPolicy.id == proposal.policy_id,
            )
            .with_for_update()
        )
        if snapshot is None or case is None or contact is None or policy is None:
            raise SQLAlchemyError("Review context unavailable")
        now = db.scalar(select(func.clock_timestamp()))
        if is_expired(now, proposal.expires_at):
            proposal.status = "EXPIRED"
            proposal.version += 1
            audit(db, principal, "EXPIRED", "DENY", started, proposal)
            db.commit()
            raise HTTPException(status_code=410, detail="Review expired")
        stale = (
            "CONTACT_CHANGED"
            if contact.version != snapshot.contact_version
            or not contact.active
            or not contact.verified
            else "CASE_CHANGED"
            if case.version != snapshot.case_version
            else "POLICY_CHANGED"
            if not policy.active or policy.revision != snapshot.policy_revision
            else None
        )
        if stale:
            try:
                with db.begin_nested():
                    proposal.status = "STALE"
                    proposal.version += 1
                    db.flush()
            except DBAPIError as exc:
                db.expire(proposal)
                if (
                    getattr(exc.orig, "sqlstate", None) == "P0001"
                    and proposal.status == "PENDING"
                    and db.scalar(select(func.clock_timestamp())) >= proposal.expires_at
                ):
                    proposal.status = "EXPIRED"
                    proposal.version += 1
                    audit(db, principal, "EXPIRED", "DENY", started, proposal)
                    db.commit()
                    raise HTTPException(
                        status_code=410, detail="Review expired"
                    ) from None
                raise
            audit(db, principal, stale, "DENY", started, proposal)
            db.commit()
            raise HTTPException(status_code=409, detail="Review is stale")
        review = ProposalReview(
            tenant_id=principal.tenant_id,
            proposal_id=proposal.id,
            reviewer_user_id=principal.user_id,
            reviewer_membership_id=member.id,
            reviewer_membership_version=member.version,
            proposal_version=proposal.version,
            decision=data.decision.upper(),
            request_key=key,
            request_fingerprint=fingerprint,
        )
        try:
            with db.begin_nested():
                db.add(review)
                db.flush()
                proposal.status = (
                    "APPROVED" if data.decision == "approve" else "REJECTED"
                )
                proposal.version += 1
                db.flush()
        except DBAPIError as exc:
            db.expire(proposal)
            if (
                getattr(exc.orig, "sqlstate", None) == "P0001"
                and proposal.status == "PENDING"
                and db.scalar(select(func.clock_timestamp())) >= proposal.expires_at
            ):
                proposal.status = "EXPIRED"
                proposal.version += 1
                audit(db, principal, "EXPIRED", "DENY", started, proposal)
                db.commit()
                raise HTTPException(status_code=410, detail="Review expired") from None
            raise
        audit(
            db,
            principal,
            "HUMAN_APPROVED" if data.decision == "approve" else "HUMAN_REJECTED",
            "ALLOW" if data.decision == "approve" else "REJECT",
            started,
            proposal,
        )
        db.flush()
        result = ReviewDecisionResult(
            proposal_id=proposal.id,
            status=proposal.status,
            decision=data.decision,
            version=proposal.version,
            decided_at=review.decided_at,
        )
        db.commit()
        response.headers["Cache-Control"] = "no-store"
        return result
    except SQLAlchemyError:
        db.rollback()
        logger.warning("review_service_unavailable")
        raise HTTPException(status_code=503, detail="Review unavailable") from None
