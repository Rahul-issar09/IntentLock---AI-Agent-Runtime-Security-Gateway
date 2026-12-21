from datetime import timedelta
import os
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    ActionProposal,
    Agent,
    AuditEvent,
    Contact,
    Membership,
    ProposalSnapshot,
    SecurityPolicy,
    SupportCase,
    Tenant,
    User,
)
from app.security_schemas import AuditMetadata, PolicyConfig


@pytest.fixture
def db():
    url = os.environ.get("INTENTLOCK_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("INTENTLOCK_TEST_DATABASE_URL not configured")
    if (
        not url.startswith("postgresql+psycopg://")
        or not urlsplit(url).path.lstrip("/").endswith("_test")
        or url == os.environ.get("DATABASE_URL")
    ):
        pytest.fail("A distinct PostgreSQL test database is required")
    engine = create_engine(url)
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(
            bind=connection, join_transaction_mode="create_savepoint"
        ) as session:
            yield session
        transaction.rollback()
    engine.dispose()


def seed_context(db):
    tag = uuid4().hex
    tenant = Tenant(slug="security-" + tag)
    user = User(login="security-" + tag, password_hash="synthetic-hash")
    db.add_all([tenant, user])
    db.flush()
    member = Membership(tenant_id=tenant.id, user_id=user.id, team="support")
    agent = Agent(tenant_id=tenant.id, name="assistant")
    contact = Contact(
        tenant_id=tenant.id,
        display_name="Example",
        email="synthetic@example.invalid",
        verified=True,
    )
    db.add_all([member, agent, contact])
    db.flush()
    case = SupportCase(
        tenant_id=tenant.id,
        reference="S-1",
        contact_id=contact.id,
        assigned_team="support",
        title="Synthetic",
        public_description="Synthetic public",
    )
    policy = SecurityPolicy(
        tenant_id=tenant.id,
        author_membership_id=member.id,
        name="default",
        description="Synthetic",
        revision=1,
        active=True,
        configuration={
            "allowed_tools": ["read_case", "propose_reply"],
            "require_review": True,
        },
    )
    db.add_all([case, policy])
    db.flush()
    return tenant, user, member, agent, contact, case, policy


@pytest.fixture
def context(db):
    return seed_context(db)


def proposal_for(ctx, key=None):
    tenant, user, member, agent, contact, case, policy = ctx
    return ActionProposal(
        tenant_id=tenant.id,
        actor_user_id=user.id,
        membership_id=member.id,
        agent_id=agent.id,
        case_id=case.id,
        contact_id=contact.id,
        policy_id=policy.id,
        tool="propose_reply",
        request_key=key or uuid4().hex,
        request_fingerprint="synthetic-fingerprint",
    )


def snapshot_for(ctx, proposal):
    tenant, _, member, agent, contact, case, policy = ctx
    return ProposalSnapshot(
        tenant_id=tenant.id,
        proposal_id=proposal.id,
        tool=proposal.tool,
        operation="draft_reply",
        draft="Synthetic draft",
        destination=contact.email,
        contact_version=contact.version,
        case_version=case.version,
        membership_version=member.version,
        agent_version=agent.version,
        policy_revision=policy.revision,
    )


def rejects(db, obj):
    with pytest.raises((IntegrityError, DBAPIError)):
        with db.begin_nested():
            db.add(obj)
            db.flush()


def test_strict_schema_allowlists():
    assert (
        PolicyConfig.model_validate({"allowed_tools": ["read_case"]}).require_review
        is True
    )
    assert AuditMetadata.model_validate({"channel": "REST"}).channel == "REST"
    with pytest.raises(ValidationError):
        PolicyConfig.model_validate({"allowed_tools": ["send"], "extra": "secret"})
    with pytest.raises(ValidationError):
        AuditMetadata.model_validate({"prompt": "private"})


def test_policy_history_and_uniqueness(db, context):
    tenant, _, member, _, _, _, policy = context
    rejects(
        db,
        SecurityPolicy(
            tenant_id=tenant.id,
            author_membership_id=member.id,
            name="dup",
            description="x",
            revision=1,
            configuration={"allowed_tools": [], "require_review": True},
        ),
    )
    rejects(
        db,
        SecurityPolicy(
            tenant_id=tenant.id,
            author_membership_id=member.id,
            name="active",
            description="x",
            revision=2,
            active=True,
            configuration={"allowed_tools": [], "require_review": True},
        ),
    )
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text("UPDATE security_policies SET name='rewritten' WHERE id=:id"),
                {"id": policy.id},
            )
    policy.active = False
    db.flush()
    new = SecurityPolicy(
        tenant_id=tenant.id,
        author_membership_id=member.id,
        name="new",
        description="x",
        revision=2,
        active=True,
        configuration={"allowed_tools": [], "require_review": True},
    )
    db.add(new)
    db.flush()
    assert policy.revision == 1 and policy.configuration["require_review"] is True


def test_proposal_snapshot_immutability_and_idempotency(db, context):
    proposal = proposal_for(context, key="same-key")
    db.add(proposal)
    db.flush()
    assert (
        proposal.status == "PENDING"
        and proposal.expires_at - proposal.created_at == timedelta(minutes=5)
    )
    snapshot = snapshot_for(context, proposal)
    db.add(snapshot)
    db.flush()
    db.execute(text("SET CONSTRAINTS proposal_snapshot_required IMMEDIATE"))
    rejects(db, snapshot_for(context, proposal))
    rejects(db, proposal_for(context, key="same-key"))
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text("UPDATE proposal_snapshots SET draft='replace' WHERE id=:id"),
                {"id": snapshot.id},
            )
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text("DELETE FROM proposal_snapshots WHERE id=:id"), {"id": snapshot.id}
            )
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text("UPDATE action_proposals SET expires_at=created_at WHERE id=:id"),
                {"id": proposal.id},
            )


def test_audit_metadata_and_immutability(db, context):
    tenant, _, member, agent, _, _, policy = context
    audit = AuditEvent(
        tenant_id=tenant.id,
        actor_membership_id=member.id,
        agent_id=agent.id,
        policy_id=policy.id,
        correlation_id=uuid4(),
        category="POLICY",
        decision="REVIEW",
        reason_code="REVIEW_REQUIRED",
        duration_ms=1,
        safe_metadata={"channel": "REST", "operation": "propose_reply"},
    )
    db.add(audit)
    db.flush()
    assert "draft" not in audit.safe_metadata
    rejects(
        db,
        AuditEvent(
            tenant_id=tenant.id,
            correlation_id=uuid4(),
            category="POLICY",
            decision="DENY",
            reason_code="RESTRICTED_CONTENT",
            duration_ms=1,
            safe_metadata={"prompt": "PRIVATE_TEST_42"},
        ),
    )
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text("UPDATE audit_events SET reason_code='AUTH_FAILED' WHERE id=:id"),
                {"id": audit.id},
            )
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(text("DELETE FROM audit_events WHERE id=:id"), {"id": audit.id})


def test_cross_tenant_links_and_status_rejected(db, context):
    tenant, _, member, _, _, _, _ = context
    other = Tenant(slug="other-" + uuid4().hex)
    db.add(other)
    db.flush()
    rejects(
        db,
        SecurityPolicy(
            tenant_id=other.id,
            author_membership_id=member.id,
            name="wrong",
            description="x",
            revision=1,
            configuration={"allowed_tools": [], "require_review": True},
        ),
    )
    foreign_agent = Agent(tenant_id=other.id, name="foreign")
    foreign_contact = Contact(
        tenant_id=other.id, display_name="Other", email="other@example.invalid"
    )
    db.add_all([foreign_agent, foreign_contact])
    db.flush()
    p = proposal_for(context)
    p.agent_id = foreign_agent.id
    rejects(db, p)
    p = proposal_for(context)
    p.contact_id = foreign_contact.id
    rejects(db, p)
    p = proposal_for(context)
    p.tenant_id = other.id
    rejects(db, p)
    same_tenant_contact = Contact(
        tenant_id=tenant.id, display_name="Other", email="other-same@example.invalid"
    )
    db.add(same_tenant_contact)
    db.flush()
    p = proposal_for(context)
    p.contact_id = same_tenant_contact.id
    rejects(db, p)
    other_context = seed_context(db)
    p = proposal_for(context)
    p.policy_id = other_context[-1].id
    rejects(db, p)
    p = proposal_for(context)
    p.status = "APPROVED"
    rejects(db, p)
    p = proposal_for(context)
    p.status = "NOT_A_STATUS"
    rejects(db, p)
    assert tenant.id != other.id


def test_snapshot_matches_server_context(db, context):
    proposal = proposal_for(context)
    db.add(proposal)
    db.flush()
    wrong = snapshot_for(context, proposal)
    wrong.destination = "other@example.invalid"
    rejects(db, wrong)
    db.add(snapshot_for(context, proposal))
    db.flush()
    missing = proposal_for(context)
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.add(missing)
            db.flush()
            db.execute(text("SET CONSTRAINTS proposal_snapshot_required IMMEDIATE"))


def test_policy_and_audit_database_allowlists(db, context):
    tenant, _, member, _, _, _, _ = context
    bad = SecurityPolicy(
        tenant_id=tenant.id,
        author_membership_id=member.id,
        name="bad",
        description="x",
        revision=2,
        configuration={"allowed_tools": ["send"], "require_review": True},
    )
    rejects(db, bad)
    event = AuditEvent(
        tenant_id=tenant.id,
        correlation_id=uuid4(),
        category="SYSTEM",
        decision="ERROR",
        reason_code="PRIVATE_TEST_42",
        duration_ms=1,
        safe_metadata={},
    )
    rejects(db, event)
    event = AuditEvent(
        tenant_id=tenant.id,
        correlation_id=uuid4(),
        category="SYSTEM",
        decision="ERROR",
        reason_code="SYSTEM_ERROR",
        duration_ms=1,
        safe_metadata={"channel": "full-address@example.invalid"},
    )
    rejects(db, event)


def test_concurrent_duplicate_proposals_are_unique():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from alembic import command
    from alembic.config import Config

    url = os.environ.get("INTENTLOCK_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("INTENTLOCK_TEST_DATABASE_URL not configured")
    if (
        not url.startswith("postgresql+psycopg://")
        or not urlsplit(url).path.lstrip("/").endswith("_test")
        or url == os.environ.get("DATABASE_URL")
    ):
        pytest.fail("A distinct PostgreSQL test database is required")
    schema = "intentlock_concurrent_" + uuid4().hex
    engine = create_engine(url, pool_size=3)
    created = False
    try:
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        with engine.begin() as connection:
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            cfg = Config("alembic.ini")
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "head")
        tenant_id, user_id, member_id, agent_id, contact_id, case_id, policy_id = [
            uuid4() for _ in range(7)
        ]
        with engine.begin() as connection:
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            with Session(
                bind=connection, join_transaction_mode="create_savepoint"
            ) as seed:
                seed.add_all(
                    [
                        Tenant(id=tenant_id, slug="north"),
                        User(
                            id=user_id, login="operator", password_hash="synthetic-hash"
                        ),
                    ]
                )
                seed.flush()
                seed.add_all(
                    [
                        Membership(
                            id=member_id,
                            tenant_id=tenant_id,
                            user_id=user_id,
                            team="support",
                        ),
                        Agent(id=agent_id, tenant_id=tenant_id, name="agent"),
                        Contact(
                            id=contact_id,
                            tenant_id=tenant_id,
                            display_name="Synthetic",
                            email="synthetic@example.invalid",
                            verified=True,
                        ),
                    ]
                )
                seed.flush()
                seed.add_all(
                    [
                        SupportCase(
                            id=case_id,
                            tenant_id=tenant_id,
                            reference="C-1",
                            contact_id=contact_id,
                            assigned_team="support",
                            title="Synthetic",
                            public_description="Synthetic",
                        ),
                        SecurityPolicy(
                            id=policy_id,
                            tenant_id=tenant_id,
                            author_membership_id=member_id,
                            name="default",
                            description="Synthetic",
                            revision=1,
                            configuration={
                                "allowed_tools": ["propose_reply"],
                                "require_review": True,
                            },
                        ),
                    ]
                )
                seed.commit()
        gate = Barrier(2, timeout=15)

        def attempt():
            try:
                with Session(engine) as session:
                    session.execute(text(f'SET LOCAL search_path TO "{schema}"'))
                    proposal = ActionProposal(
                        tenant_id=tenant_id,
                        actor_user_id=user_id,
                        membership_id=member_id,
                        agent_id=agent_id,
                        case_id=case_id,
                        contact_id=contact_id,
                        policy_id=policy_id,
                        tool="propose_reply",
                        request_key="same-key",
                        request_fingerprint="synthetic",
                    )
                    session.add(proposal)
                    gate.wait()
                    session.flush()
                    session.add(
                        ProposalSnapshot(
                            tenant_id=tenant_id,
                            proposal_id=proposal.id,
                            tool="propose_reply",
                            operation="draft_reply",
                            draft="Synthetic",
                            destination="synthetic@example.invalid",
                            contact_version=1,
                            case_version=1,
                            membership_version=1,
                            agent_version=1,
                            policy_revision=1,
                        )
                    )
                    session.commit()
                    return "created"
            except IntegrityError as exc:
                assert exc.orig.sqlstate == "23505"
                assert "request_key" in exc.orig.diag.constraint_name
                return "duplicate"

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(attempt) for _ in range(2)]
            assert sorted(f.result(timeout=30) for f in futures) == [
                "created",
                "duplicate",
            ]
        with engine.begin() as connection:
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            assert (
                connection.execute(
                    text("SELECT count(*) FROM action_proposals")
                ).scalar_one()
                == 1
            )
            assert (
                connection.execute(
                    text("SELECT count(*) FROM proposal_snapshots")
                ).scalar_one()
                == 1
            )
    finally:
        if created:
            # Only the exact random schema created above is ever removed.
            with engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        engine.dispose()


def test_existing_resources_survive_security_upgrade_and_downgrade(db):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    schema = "intentlock_test_" + uuid4().hex
    conn = db.connection()
    conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    cfg = Config("alembic.ini")
    cfg.attributes["connection"] = conn
    command.upgrade(cfg, "0003_enterprise_resources")
    tenant_id, user_id, member_id, contact_id, case_id = [uuid4() for _ in range(5)]
    conn.execute(
        text("INSERT INTO tenants (id,slug) VALUES (:id,'existing')"), {"id": tenant_id}
    )
    conn.execute(
        text(
            "INSERT INTO users (id,login,password_hash) VALUES (:id,'existing','synthetic-hash')"
        ),
        {"id": user_id},
    )
    conn.execute(
        text(
            "INSERT INTO memberships (id,tenant_id,user_id,team) VALUES (:id,:tenant,:user,'support')"
        ),
        {"id": member_id, "tenant": tenant_id, "user": user_id},
    )
    conn.execute(
        text(
            "INSERT INTO contacts (id,tenant_id,display_name,email) VALUES (:id,:tenant,'Synthetic','synthetic@example.invalid')"
        ),
        {"id": contact_id, "tenant": tenant_id},
    )
    conn.execute(
        text(
            "INSERT INTO support_cases (id,tenant_id,reference,contact_id,assigned_team,title,public_description) VALUES (:id,:tenant,'C-1',:contact,'support','Synthetic','Public')"
        ),
        {"id": case_id, "tenant": tenant_id, "contact": contact_id},
    )
    command.upgrade(cfg, "head")
    assert (
        conn.execute(
            text(
                "SELECT contact_id FROM support_cases WHERE tenant_id=:tenant AND id=:id"
            ),
            {"tenant": tenant_id, "id": case_id},
        ).scalar_one()
        == contact_id
    )
    assert (
        conn.execute(
            text("SELECT user_id FROM memberships WHERE tenant_id=:tenant AND id=:id"),
            {"tenant": tenant_id, "id": member_id},
        ).scalar_one()
        == user_id
    )
    assert {
        "security_policies",
        "action_proposals",
        "proposal_snapshots",
        "audit_events",
    }.issubset(set(inspect(conn).get_table_names(schema=schema)))
    command.downgrade(cfg, "0003_enterprise_resources")
    assert (
        conn.execute(
            text(
                "SELECT reference FROM support_cases WHERE tenant_id=:tenant AND id=:id"
            ),
            {"tenant": tenant_id, "id": case_id},
        ).scalar_one()
        == "C-1"
    )
    assert "action_proposals" not in inspect(conn).get_table_names(schema=schema)


def test_same_idempotency_key_in_distinct_tenants(db, context):
    other = seed_context(db)
    first = proposal_for(context, key="shared-synthetic-key")
    second = proposal_for(other, key="shared-synthetic-key")
    db.add_all([first, second])
    db.flush()
    db.add_all([snapshot_for(context, first), snapshot_for(other, second)])
    db.flush()
    db.execute(text("SET CONSTRAINTS proposal_snapshot_required IMMEDIATE"))
    assert first.id != second.id and first.tenant_id != second.tenant_id
