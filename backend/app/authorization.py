"""Centralized principal, human grants, and trusted-agent scope decisions."""

import logging
from dataclasses import dataclass
from time import perf_counter_ns
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import auth
from app.database import get_db
from app.models import (
    Agent,
    AgentScope,
    AuditEvent,
    Membership,
    MembershipRole,
    Permission,
    Role,
    RolePermission,
    SupportCase,
    User,
)

ROLE_PERMISSIONS = {
    "OPERATOR": frozenset({"cases.read", "drafts.create", "proposals.create"}),
    "REVIEWER": frozenset({"reviews.read", "reviews.approve", "reviews.reject"}),
    "AUDITOR": frozenset({"audit.read", "receipts.read"}),
}
logger = logging.getLogger("intentlock.authorization")
TOOL_PERMISSIONS = {"read_case": "cases.read", "propose_reply": "proposals.create"}


def provision_role_definitions(db: Session, tenant_id: UUID) -> None:
    """Explicit administrator operation; adds missing definitions, never removes grants."""
    for name, permission_names in ROLE_PERMISSIONS.items():
        role = db.scalar(
            select(Role).where(Role.tenant_id == tenant_id, Role.name == name)
        )
        if role is None:
            role = Role(tenant_id=tenant_id, name=name)
            db.add(role)
            db.flush()
        for permission_name in sorted(permission_names):
            permission = db.scalar(
                select(Permission).where(Permission.name == permission_name)
            )
            if permission is None:
                permission = Permission(name=permission_name)
                db.add(permission)
                db.flush()
            existing = db.get(RolePermission, (tenant_id, role.id, permission.id))
            if existing is None:
                db.add(
                    RolePermission(
                        tenant_id=tenant_id,
                        role_id=role.id,
                        permission_id=permission.id,
                    )
                )
                db.flush()


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    tenant_id: UUID
    membership_id: UUID
    team: str
    membership_version: int
    roles: frozenset[str]
    permissions: frozenset[str]


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str


def grants(
    db: Session, membership: Membership
) -> tuple[frozenset[str], frozenset[str]]:
    role_rows = db.scalars(
        select(Role.name)
        .join(
            MembershipRole,
            (MembershipRole.role_id == Role.id)
            & (MembershipRole.tenant_id == Role.tenant_id),
        )
        .where(
            MembershipRole.tenant_id == membership.tenant_id,
            MembershipRole.membership_id == membership.id,
        )
    )
    roles = frozenset(role_rows)
    permission_rows = db.scalars(
        select(Permission.name)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(
            MembershipRole,
            (MembershipRole.tenant_id == RolePermission.tenant_id)
            & (MembershipRole.role_id == RolePermission.role_id),
        )
        .where(
            MembershipRole.tenant_id == membership.tenant_id,
            MembershipRole.membership_id == membership.id,
        )
    )
    return roles, frozenset(permission_rows)


def record(
    db: Session,
    principal: Principal,
    decision: Decision,
    started: int,
    *,
    agent_id: UUID | None = None,
    operation: str | None = "read_case",
    channel: str = "REST",
) -> None:
    duration_ms = max(1, (perf_counter_ns() - started + 999_999) // 1_000_000)
    metadata = {"channel": channel}
    if operation is not None:
        metadata["operation"] = operation
    db.add(
        AuditEvent(
            tenant_id=principal.tenant_id,
            actor_membership_id=principal.membership_id,
            agent_id=agent_id,
            correlation_id=uuid4(),
            category="AUTHORIZATION",
            decision=("REVIEW" if decision.reason == "REVIEW_REQUIRED" else "ALLOW")
            if decision.allowed
            else "DENY",
            reason_code=decision.reason,
            duration_ms=duration_ms,
            safe_metadata=metadata,
        )
    )


def principal_from_request(
    request: Request, db: Session = Depends(get_db)
) -> Principal:
    auth.secret()
    request.state.authorization_started = perf_counter_ns()
    try:
        row = auth.resolve(db, request.cookies.get(auth.COOKIE))
        if not auth.valid(row):
            if (
                row
                and row[0].revoked_at is None
                and (not row[1].active or not row[2].active)
            ):
                member = row[2]
                temporary = Principal(
                    row[1].id,
                    member.tenant_id,
                    member.id,
                    member.team,
                    member.version,
                    frozenset(),
                    frozenset(),
                )
                started = request.state.authorization_started
                record(db, temporary, Decision(False, "MEMBERSHIP_INACTIVE"), started)
                db.commit()
            raise HTTPException(status_code=401, detail="Authentication required")
        _, user, member, _ = row
        roles, permissions = grants(db, member)
        return Principal(
            user.id,
            member.tenant_id,
            member.id,
            member.team,
            member.version,
            roles,
            permissions,
        )
    except SQLAlchemyError:
        db.rollback()
        logger.warning("authorization_unavailable")
        raise HTTPException(
            status_code=503, detail="Authorization unavailable"
        ) from None


def require_permission(permission: str):
    def dependency(
        request: Request,
        principal: Principal = Depends(principal_from_request),
        db: Session = Depends(get_db),
    ) -> Principal:
        if permission not in principal.permissions:
            try:
                started = request.state.authorization_started
                record(db, principal, Decision(False, "PERMISSION_MISSING"), started)
                db.commit()
            except SQLAlchemyError:
                db.rollback()
                logger.warning("authorization_unavailable")
                raise HTTPException(
                    status_code=503, detail="Authorization unavailable"
                ) from None
            raise HTTPException(status_code=403, detail="Forbidden")
        return principal

    return dependency


def case_scope(principal: Principal):
    return (
        SupportCase.tenant_id == principal.tenant_id,
        SupportCase.assigned_team == principal.team,
        (
            SupportCase.assigned_membership_id.is_(None)
            | (SupportCase.assigned_membership_id == principal.membership_id)
        ),
    )


def _decide_agent(
    db: Session, principal: Principal, trusted_agent_id: UUID, tool: str, case_id: UUID
) -> Decision:
    """Agent ID must come from a trusted server binding, never model arguments.

    Caller must write the returned decision to the audit transaction.
    """
    member = db.scalar(
        select(Membership)
        .where(
            Membership.id == principal.membership_id,
            Membership.tenant_id == principal.tenant_id,
            Membership.user_id == principal.user_id,
        )
        .execution_options(populate_existing=True)
    )
    if member is None or not member.active:
        return Decision(False, "MEMBERSHIP_INACTIVE")
    user_active = db.scalar(select(User.active).where(User.id == principal.user_id))
    if not user_active:
        return Decision(False, "MEMBERSHIP_INACTIVE")
    permission = TOOL_PERMISSIONS.get(tool)
    if permission is None:
        return Decision(False, "UNKNOWN_TOOL")
    _, permissions = grants(db, member)
    if permission not in permissions:
        return Decision(False, "PERMISSION_MISSING")
    agent = db.scalar(
        select(Agent)
        .where(Agent.id == trusted_agent_id, Agent.tenant_id == principal.tenant_id)
        .execution_options(populate_existing=True)
    )
    if agent is None:
        return Decision(False, "OUT_OF_SCOPE")
    if not agent.active:
        return Decision(False, "AGENT_INACTIVE")
    scope = db.scalar(
        select(Permission.id)
        .join(AgentScope, AgentScope.permission_id == Permission.id)
        .where(
            AgentScope.tenant_id == principal.tenant_id,
            AgentScope.agent_id == agent.id,
            Permission.name == permission,
        )
    )
    if scope is None:
        return Decision(False, "SCOPE_MISSING")
    current = Principal(
        principal.user_id,
        member.tenant_id,
        member.id,
        member.team,
        member.version,
        principal.roles,
        permissions,
    )
    case = db.scalar(
        select(SupportCase.id).where(SupportCase.id == case_id, *case_scope(current))
    )
    if case is None:
        return Decision(False, "OUT_OF_SCOPE")
    return Decision(True, "READ_OK" if tool == "read_case" else "REVIEW_REQUIRED")


def decide_agent(
    db: Session, principal: Principal, trusted_agent_id: UUID, tool: str, case_id: UUID
) -> Decision:
    """Decide and write redacted audit; caller owns commit on allow and denial.

    The agent identifier must be supplied by trusted server configuration.
    """
    started = perf_counter_ns()
    result = _decide_agent(db, principal, trusted_agent_id, tool, case_id)
    same_tenant_agent = db.scalar(
        select(Agent.id).where(
            Agent.id == trusted_agent_id, Agent.tenant_id == principal.tenant_id
        )
    )
    record(
        db,
        principal,
        result,
        started,
        agent_id=same_tenant_agent,
        operation=tool if tool in TOOL_PERMISSIONS else None,
        channel="SYSTEM",
    )
    db.flush()
    return result
