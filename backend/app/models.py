"""Identity persistence models; authorization is enforced by the application."""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, MetaData, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={"ix": "ix_%(table_name)s_%(column_0_name)s", "uq": "uq_%(table_name)s_%(column_0_N_name)s", "ck": "ck_%(table_name)s_%(constraint_name)s", "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s", "pk": "pk_%(table_name)s"})


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class UpdatedAtMixin:
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class Tenant(CreatedAtMixin, Base):
    __tablename__ = "tenants"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)


class User(CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "users"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    login: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class Membership(CreatedAtMixin, Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "user_id"), UniqueConstraint("tenant_id", "id", "user_id"), CheckConstraint("version > 0", name="version_positive"), Index("ix_memberships_tenant_active", "tenant_id", "active"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    team: Mapped[str] = mapped_column(String(80), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "name"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)


class Permission(Base):
    __tablename__ = "permissions"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "role_id"], ["roles.tenant_id", "roles.id"], ondelete="RESTRICT"),)
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    role_id: Mapped[UUID] = mapped_column(primary_key=True)
    permission_id: Mapped[UUID] = mapped_column(ForeignKey("permissions.id", ondelete="RESTRICT"), primary_key=True)


class MembershipRole(Base):
    __tablename__ = "membership_roles"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "membership_id"], ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "role_id"], ["roles.tenant_id", "roles.id"], ondelete="RESTRICT"))
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    membership_id: Mapped[UUID] = mapped_column(primary_key=True)
    role_id: Mapped[UUID] = mapped_column(primary_key=True)


class LoginSession(Base):
    __tablename__ = "sessions"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "membership_id", "user_id"], ["memberships.tenant_id", "memberships.id", "memberships.user_id"], ondelete="RESTRICT"), CheckConstraint("expires_at > created_at", name="expiry_after_creation"), Index("ix_sessions_tenant_user", "tenant_id", "user_id"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    membership_id: Mapped[UUID] = mapped_column(nullable=False)
    user_id: Mapped[UUID] = mapped_column(nullable=False)
    token_digest: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Agent(CreatedAtMixin, Base):
    __tablename__ = "agents"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "name"), CheckConstraint("version > 0", name="version_positive"), Index("ix_agents_tenant_active", "tenant_id", "active"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))


class AgentScope(Base):
    __tablename__ = "agent_scopes"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "agent_id"], ["agents.tenant_id", "agents.id"], ondelete="RESTRICT"),)
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    agent_id: Mapped[UUID] = mapped_column(primary_key=True)
    permission_id: Mapped[UUID] = mapped_column(ForeignKey("permissions.id", ondelete="RESTRICT"), primary_key=True)


class Contact(CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), CheckConstraint("version > 0", name="version_positive"), Index("ix_contacts_tenant_active", "tenant_id", "active"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    __mapper_args__ = {"version_id_col": version}


class SupportCase(CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "support_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "id", "contact_id"), UniqueConstraint("tenant_id", "reference"), ForeignKeyConstraint(["tenant_id", "contact_id"], ["contacts.tenant_id", "contacts.id"], ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "assigned_membership_id"], ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"), CheckConstraint("status IN ('open', 'closed')", name="status_valid"), CheckConstraint("priority IN ('low', 'normal', 'high', 'urgent')", name="priority_valid"), CheckConstraint("version > 0", name="version_positive"), Index("ix_support_cases_tenant_status", "tenant_id", "status"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
    reference: Mapped[str] = mapped_column(String(80), nullable=False)
    contact_id: Mapped[UUID] = mapped_column(nullable=False)
    assigned_team: Mapped[str] = mapped_column(String(80), nullable=False)
    assigned_membership_id: Mapped[UUID | None] = mapped_column(nullable=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    public_description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'open'"))
    priority: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'normal'"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    __mapper_args__ = {"version_id_col": version}


class InternalNote(CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "internal_notes"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "case_id"], ["support_cases.tenant_id", "support_cases.id"], ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "author_membership_id"], ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"), Index("ix_internal_notes_tenant_case", "tenant_id", "case_id"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    case_id: Mapped[UUID] = mapped_column(nullable=False)
    author_membership_id: Mapped[UUID] = mapped_column(nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)


class SecurityPolicy(CreatedAtMixin, Base):
    __tablename__ = "security_policies"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "revision"), ForeignKeyConstraint(["tenant_id", "author_membership_id"], ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"), CheckConstraint("revision > 0", name="revision_positive"), CheckConstraint("jsonb_typeof(configuration) = 'object' AND configuration ? 'allowed_tools' AND configuration ? 'require_review' AND jsonb_typeof(configuration->'allowed_tools') = 'array' AND configuration->'allowed_tools' <@ '[\"read_case\",\"propose_reply\"]'::jsonb AND configuration->'require_review' = 'true'::jsonb AND configuration - 'allowed_tools' - 'require_review' = '{}'::jsonb", name="configuration_valid"), Index("uq_security_policies_one_active", "tenant_id", unique=True, postgresql_where=text("active")))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
    author_membership_id: Mapped[UUID] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    configuration: Mapped[dict] = mapped_column(JSONB, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))


class ActionProposal(CreatedAtMixin, Base):
    __tablename__ = "action_proposals"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "actor_user_id", "tool", "request_key"), ForeignKeyConstraint(["tenant_id", "membership_id", "actor_user_id"], ["memberships.tenant_id", "memberships.id", "memberships.user_id"], ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "agent_id"], ["agents.tenant_id", "agents.id"], ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "case_id", "contact_id"], ["support_cases.tenant_id", "support_cases.id", "support_cases.contact_id"], ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "contact_id"], ["contacts.tenant_id", "contacts.id"], ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "policy_id"], ["security_policies.tenant_id", "security_policies.id"], ondelete="RESTRICT"), CheckConstraint("status IN ('PENDING', 'APPROVED', 'REJECTED', 'EXPIRED', 'STALE', 'DENIED', 'SENT_SIMULATED')", name="status_valid"), CheckConstraint("expires_at > created_at", name="expiry_after_creation"), CheckConstraint("version > 0", name="version_positive"), Index("ix_action_proposals_tenant_status", "tenant_id", "status"), Index("ix_action_proposals_expiry", "expires_at"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(nullable=False)
    membership_id: Mapped[UUID] = mapped_column(nullable=False)
    agent_id: Mapped[UUID] = mapped_column(nullable=False)
    case_id: Mapped[UUID] = mapped_column(nullable=False)
    contact_id: Mapped[UUID] = mapped_column(nullable=False)
    policy_id: Mapped[UUID] = mapped_column(nullable=False)
    tool: Mapped[str] = mapped_column(String(80), nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default=text("'PENDING'"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now() + interval '5 minutes'"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))


class ProposalSnapshot(CreatedAtMixin, Base):
    __tablename__ = "proposal_snapshots"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "proposal_id"], ["action_proposals.tenant_id", "action_proposals.id"], ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "case_assigned_membership_id"], ["memberships.tenant_id", "memberships.id"], name="fk_snapshot_assigned_membership", ondelete="RESTRICT"), UniqueConstraint("tenant_id", "proposal_id"), CheckConstraint("contact_version > 0 AND case_version > 0 AND membership_version > 0 AND agent_version > 0 AND policy_revision > 0", name="versions_positive"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    proposal_id: Mapped[UUID] = mapped_column(nullable=False)
    tool: Mapped[str] = mapped_column(String(80), nullable=False)
    operation: Mapped[str] = mapped_column(String(80), nullable=False)
    draft: Mapped[str] = mapped_column(Text, nullable=False)
    destination: Mapped[str] = mapped_column(String(320), nullable=False)
    contact_version: Mapped[int] = mapped_column(Integer, nullable=False)
    case_version: Mapped[int] = mapped_column(Integer, nullable=False)
    membership_version: Mapped[int] = mapped_column(Integer, nullable=False)
    agent_version: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    case_assigned_team: Mapped[str | None] = mapped_column(String(80), nullable=True)
    case_assigned_membership_id: Mapped[UUID | None] = mapped_column(nullable=True)


class ProposalReview(Base):
    __tablename__ = "proposal_reviews"
    __table_args__ = (
        UniqueConstraint("tenant_id", "proposal_id"),
        UniqueConstraint("tenant_id", "reviewer_user_id", "request_key"),
        ForeignKeyConstraint(["tenant_id", "proposal_id"], ["action_proposals.tenant_id", "action_proposals.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "reviewer_membership_id", "reviewer_user_id"], ["memberships.tenant_id", "memberships.id", "memberships.user_id"], ondelete="RESTRICT"),
        CheckConstraint("decision IN ('APPROVE', 'REJECT')", name="decision_valid"),
        CheckConstraint("reviewer_membership_version > 0 AND proposal_version > 0", name="versions_positive"),
        Index("ix_proposal_reviews_tenant_reviewer", "tenant_id", "reviewer_membership_id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(nullable=False)
    proposal_id: Mapped[UUID] = mapped_column(nullable=False)
    reviewer_user_id: Mapped[UUID] = mapped_column(nullable=False)
    reviewer_membership_id: Mapped[UUID] = mapped_column(nullable=False)
    reviewer_membership_version: Mapped[int] = mapped_column(Integer, nullable=False)
    proposal_version: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp())


class AuditEvent(CreatedAtMixin, Base):
    __tablename__ = "audit_events"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "actor_membership_id"], ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "requester_membership_id"], ["memberships.tenant_id", "memberships.id"], name="fk_audit_requester_membership", ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "reviewer_membership_id"], ["memberships.tenant_id", "memberships.id"], name="fk_audit_reviewer_membership", ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "agent_id"], ["agents.tenant_id", "agents.id"], ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "proposal_id"], ["action_proposals.tenant_id", "action_proposals.id"], ondelete="RESTRICT"), ForeignKeyConstraint(["tenant_id", "policy_id"], ["security_policies.tenant_id", "security_policies.id"], ondelete="RESTRICT"), CheckConstraint("duration_ms >= 0", name="duration_nonnegative"), CheckConstraint("policy_revision IS NULL OR policy_revision > 0", name="policy_revision_positive"), CheckConstraint("reason_code IN ('READ_OK', 'READ_FILTERED', 'OUT_OF_SCOPE', 'REVIEW_REQUIRED', 'UNKNOWN_TOOL', 'SCOPE_MISSING', 'MEMBERSHIP_INACTIVE', 'INVALID_SCHEMA', 'RESTRICTED_CONTENT', 'CONTACT_UNVERIFIED', 'CASE_CLOSED', 'REVIEWER_FORBIDDEN', 'HUMAN_REJECTED', 'EXPIRED', 'HUMAN_APPROVED', 'COMMITTED', 'CONTACT_CHANGED', 'POLICY_CHANGED', 'CASE_CHANGED', 'POLICY_UNAVAILABLE', 'AUTH_FAILED', 'SYSTEM_ERROR', 'AUTH_SUCCESS', 'SESSION_CREATED', 'SESSION_EXPIRED', 'SESSION_REVOKED', 'LOGOUT', 'RATE_LIMITED', 'PERMISSION_MISSING', 'AGENT_INACTIVE', 'AGENT_SCOPE_MISSING', 'REVALIDATION_OK', 'DISPATCHER_FORBIDDEN', 'SNAPSHOT_INVALID', 'REQUESTER_FORBIDDEN', 'AGENT_CHANGED', 'NOT_APPROVED')", name="reason_code_valid"), CheckConstraint("jsonb_typeof(safe_metadata) = 'object' AND safe_metadata - 'channel' - 'operation' = '{}'::jsonb AND (NOT safe_metadata ? 'channel' OR COALESCE(safe_metadata->>'channel' IN ('REST', 'MCP', 'SYSTEM'), false)) AND (NOT safe_metadata ? 'operation' OR COALESCE(safe_metadata->>'operation' IN ('read_case', 'propose_reply', 'login', 'logout', 'review', 'dispatch'), false))", name="safe_metadata_valid"), CheckConstraint("decision IN ('ALLOW', 'DENY', 'REJECT', 'REVIEW', 'ERROR')", name="decision_valid"), CheckConstraint("category IN ('AUTHENTICATION', 'AUTHORIZATION', 'POLICY', 'PROPOSAL', 'DENIAL', 'APPROVAL', 'EXECUTION', 'SYSTEM')", name="category_valid"), Index("ix_audit_tenant_time", "tenant_id", "created_at"), Index("ix_audit_correlation", "correlation_id"), Index("ix_audit_actor_time", "tenant_id", "actor_membership_id", "created_at"), Index("ix_audit_agent_time", "tenant_id", "agent_id", "created_at"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
    correlation_id: Mapped[UUID] = mapped_column(nullable=False)
    actor_membership_id: Mapped[UUID | None] = mapped_column(nullable=True)
    requester_membership_id: Mapped[UUID | None] = mapped_column(nullable=True)
    reviewer_membership_id: Mapped[UUID | None] = mapped_column(nullable=True)
    policy_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agent_id: Mapped[UUID | None] = mapped_column(nullable=True)
    proposal_id: Mapped[UUID | None] = mapped_column(nullable=True)
    policy_id: Mapped[UUID | None] = mapped_column(nullable=True)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(80), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    safe_metadata: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
