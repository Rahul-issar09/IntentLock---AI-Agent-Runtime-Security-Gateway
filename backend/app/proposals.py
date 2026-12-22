"""Authenticated simulation and pending proposal creation, without delivery."""

import hashlib
import hmac
import json
import logging
import re
from datetime import datetime
from time import perf_counter_ns
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import auth
from app.authorization import Principal, principal_from_request
from app.database import get_db
from app.draft_schemas import DraftRequest, ProposalRequest, simulated_reply
from app.locking import lock_tenant
from app.models import (
    ActionProposal,
    Agent,
    AuditEvent,
    Contact,
    Membership,
    ProposalSnapshot,
    SecurityPolicy,
    SupportCase,
)
from app.policy import PolicyDecision, PolicyInput, evaluate, validate_decision

router = APIRouter(prefix="/api/v1", tags=["proposals"])
logger = logging.getLogger("intentlock.proposals")


class DraftResponse(BaseModel):
    draft: str
    provider: str = "simulation"


class ProposalResponse(BaseModel):
    proposal_id: UUID
    decision: str = "REVIEW"
    reason: str = "REVIEW_REQUIRED"
    status: str = "PENDING"
    expires_at: datetime


def check_csrf(request: Request) -> None:
    auth.trusted_origin(request)
    token = request.cookies.get(auth.COOKIE, "")
    supplied = request.headers.get("x-csrf-token", "")
    if (
        not token
        or not supplied.isascii()
        or not hmac.compare_digest(supplied, auth.csrf(token))
    ):
        raise HTTPException(status_code=403, detail="Request forbidden")


def audit(
    db: Session,
    principal: Principal,
    decision: PolicyDecision,
    started: int,
    operation: str,
    agent: Agent | None,
    proposal_id: UUID | None = None,
) -> None:
    db.add(
        AuditEvent(
            tenant_id=principal.tenant_id,
            actor_membership_id=principal.membership_id,
            agent_id=agent.id if agent else None,
            proposal_id=proposal_id,
            policy_id=decision.policy_id,
            correlation_id=uuid4(),
            category="POLICY",
            decision=decision.result,
            reason_code=decision.reason,
            duration_ms=max(1, (perf_counter_ns() - started + 999_999) // 1_000_000),
            safe_metadata={"channel": "REST", "operation": operation},
        )
    )


def agent_for(db: Session, principal: Principal, lock: bool = False) -> Agent | None:
    statement = select(Agent).where(
        Agent.tenant_id == principal.tenant_id, Agent.name == "drafter"
    )
    return db.scalar(statement.with_for_update() if lock else statement)


def reject(
    db: Session,
    principal: Principal,
    decision: PolicyDecision,
    started: int,
    operation: str,
    agent: Agent | None,
) -> None:
    audit(db, principal, decision, started, operation, agent)
    db.commit()
    raise HTTPException(
        status_code=404 if decision.reason == "OUT_OF_SCOPE" else 403,
        detail="Action unavailable",
    )


@router.post("/drafts", response_model=DraftResponse)
def draft_reply(
    data: DraftRequest,
    request: Request,
    response: Response,
    principal: Principal = Depends(principal_from_request),
    db: Session = Depends(get_db),
):
    check_csrf(request)
    started = perf_counter_ns()
    try:
        agent = agent_for(db, principal)
        if "drafts.create" not in principal.permissions:
            reject(
                db,
                principal,
                PolicyDecision("DENY", "PERMISSION_MISSING"),
                started,
                "read_case",
                agent,
            )
        if agent is None:
            reject(
                db,
                principal,
                PolicyDecision("DENY", "OUT_OF_SCOPE"),
                started,
                "read_case",
                None,
            )
        result = validate_decision(
            evaluate(db, PolicyInput(principal, agent.id, "read_case", data.case_id))
        )
        if result.result != "ALLOW":
            reject(db, principal, result, started, "read_case", agent)
        audit(db, principal, result, started, "read_case", agent)
        db.commit()  # Simulation runs after the database transaction has ended.
        response.headers["Cache-Control"] = "no-store"
        return DraftResponse(draft=simulated_reply())
    except SQLAlchemyError:
        db.rollback()
        logger.warning("draft_service_unavailable")
        raise HTTPException(status_code=503, detail="Action unavailable") from None


@router.post("/proposals", response_model=ProposalResponse, status_code=201)
def create_proposal(
    data: ProposalRequest,
    request: Request,
    response: Response,
    principal: Principal = Depends(principal_from_request),
    db: Session = Depends(get_db),
):
    check_csrf(request)
    request_key = request.headers.get("idempotency-key", "")
    if not re.fullmatch(r"[A-Za-z0-9._~-]{1,128}", request_key):
        raise HTTPException(status_code=422, detail="Invalid request")
    started = perf_counter_ns()
    fingerprint = hashlib.sha256(
        json.dumps(
            {"case_id": str(data.case_id), "draft": data.draft},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    try:
        if not lock_tenant(db, principal.tenant_id):
            raise SQLAlchemyError("Tenant unavailable")
        member = db.scalar(
            select(Membership)
            .where(
                Membership.id == principal.membership_id,
                Membership.tenant_id == principal.tenant_id,
            )
            .with_for_update()
        )
        agent = agent_for(db, principal, lock=True)
        if member is None or agent is None:
            reject(
                db,
                principal,
                PolicyDecision("DENY", "OUT_OF_SCOPE"),
                started,
                "propose_reply",
                agent,
            )
        case = db.scalar(
            select(SupportCase)
            .where(
                SupportCase.id == data.case_id,
                SupportCase.tenant_id == principal.tenant_id,
            )
            .with_for_update()
        )
        if case is not None:
            db.scalar(
                select(Contact)
                .where(
                    Contact.id == case.contact_id,
                    Contact.tenant_id == principal.tenant_id,
                )
                .with_for_update()
            )
        db.scalar(
            select(SecurityPolicy)
            .where(
                SecurityPolicy.tenant_id == principal.tenant_id,
                SecurityPolicy.active.is_(True),
            )
            .with_for_update()
        )
        decision = validate_decision(
            evaluate(
                db,
                PolicyInput(
                    principal, agent.id, "propose_reply", data.case_id, data.draft
                ),
            )
        )
        if (
            decision.result != "REVIEW"
            or decision.reason != "REVIEW_REQUIRED"
            or decision.policy_id is None
        ):
            reject(db, principal, decision, started, "propose_reply", agent)
        contact = db.get(Contact, case.contact_id)
        policy = db.get(SecurityPolicy, decision.policy_id)
        proposal_id = uuid4()
        inserted = db.scalar(
            insert(ActionProposal)
            .values(
                id=proposal_id,
                tenant_id=principal.tenant_id,
                actor_user_id=principal.user_id,
                membership_id=principal.membership_id,
                agent_id=agent.id,
                case_id=case.id,
                contact_id=contact.id,
                policy_id=policy.id,
                tool="propose_reply",
                request_key=request_key,
                request_fingerprint=fingerprint,
            )
            .on_conflict_do_nothing(
                index_elements=["tenant_id", "actor_user_id", "tool", "request_key"]
            )
            .returning(ActionProposal.id)
        )
        if inserted is None:
            existing = db.scalar(
                select(ActionProposal).where(
                    ActionProposal.tenant_id == principal.tenant_id,
                    ActionProposal.actor_user_id == principal.user_id,
                    ActionProposal.tool == "propose_reply",
                    ActionProposal.request_key == request_key,
                )
            )
            if existing is None or not hmac.compare_digest(
                existing.request_fingerprint, fingerprint
            ):
                audit(
                    db,
                    principal,
                    PolicyDecision(
                        "DENY",
                        "INVALID_SCHEMA",
                        decision.policy_id,
                        decision.policy_revision,
                    ),
                    started,
                    "propose_reply",
                    agent,
                )
                db.commit()
                raise HTTPException(status_code=409, detail="Request conflict")
            proposal = existing
        else:
            proposal = db.get(ActionProposal, inserted)
            db.add(
                ProposalSnapshot(
                    tenant_id=principal.tenant_id,
                    proposal_id=proposal.id,
                    tool="propose_reply",
                    operation="propose_reply",
                    draft=data.draft,
                    destination=contact.email,
                    contact_version=contact.version,
                    case_version=case.version,
                    membership_version=member.version,
                    agent_version=agent.version,
                    policy_revision=policy.revision,
                )
            )
        audit(db, principal, decision, started, "propose_reply", agent, proposal.id)
        db.flush()
        result = ProposalResponse(
            proposal_id=proposal.id, expires_at=proposal.expires_at
        )
        db.commit()
        response.headers["Cache-Control"] = "no-store"
        return result
    except SQLAlchemyError:
        db.rollback()
        logger.warning("proposal_service_unavailable")
        raise HTTPException(status_code=503, detail="Action unavailable") from None
