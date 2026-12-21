import os
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, delete, text
from sqlalchemy.exc import IntegrityError, DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.models import Contact, InternalNote, Membership, SupportCase, Tenant, User
from app.resource_schemas import PublicCase, RestrictedNote


@pytest.fixture
def engine():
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
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine):
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(
            bind=connection, join_transaction_mode="create_savepoint"
        ) as session:
            yield session
        transaction.rollback()


@pytest.fixture
def resources(db):
    tag = uuid4().hex
    a, b = Tenant(slug="resource-a-" + tag), Tenant(slug="resource-b-" + tag)
    user = User(login="resource-" + tag, password_hash="synthetic-hash")
    db.add_all([a, b, user])
    db.flush()
    member = Membership(tenant_id=a.id, user_id=user.id, team="support")
    ca = Contact(
        tenant_id=a.id, display_name="Example", email="a@example.invalid", verified=True
    )
    cb = Contact(tenant_id=b.id, display_name="Example", email="b@example.invalid")
    db.add_all([member, ca, cb])
    db.flush()
    case = SupportCase(
        tenant_id=a.id,
        reference="A-104",
        contact_id=ca.id,
        assigned_team="support",
        assigned_membership_id=member.id,
        title="Example",
        public_description="Public",
    )
    db.add(case)
    db.flush()
    return a, b, member, ca, cb, case


def rejects(db, instance):
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(instance)
            db.flush()


def test_creation_and_public_projection(db, resources):
    a, _, member, ca, _, case = resources
    note = InternalNote(
        tenant_id=a.id,
        case_id=case.id,
        author_membership_id=member.id,
        content="PRIVATE_TEST_42",
    )
    db.add(note)
    db.flush()
    assert ca.version == 1 and case.version == 1
    assert "PRIVATE_TEST_42" not in PublicCase.model_validate(case).model_dump_json()
    assert RestrictedNote.model_validate(note).content == "PRIVATE_TEST_42"


def test_tenant_foreign_keys_and_case_uniqueness(db, resources):
    a, b, member, ca, cb, case = resources

    def make(tenant, contact, ref="A-105", membership=None, status="open"):
        return SupportCase(
            tenant_id=tenant,
            reference=ref,
            contact_id=contact,
            assigned_team="support",
            assigned_membership_id=membership,
            title="x",
            public_description="x",
            status=status,
        )

    rejects(db, make(a.id, cb.id))
    rejects(db, make(a.id, uuid4()))
    rejects(db, make(b.id, cb.id, membership=member.id))
    rejects(db, make(a.id, ca.id, ref=case.reference))
    rejects(db, make(a.id, ca.id, status="invalid"))
    invalid_priority = make(a.id, ca.id, ref="A-106")
    invalid_priority.priority = "invalid"
    rejects(db, invalid_priority)
    other_user = User(login="other-" + uuid4().hex, password_hash="synthetic-hash")
    db.add(other_user)
    db.flush()
    other_member = Membership(tenant_id=b.id, user_id=other_user.id, team="support")
    db.add(other_member)
    db.flush()
    rejects(
        db,
        InternalNote(
            tenant_id=a.id,
            case_id=case.id,
            author_membership_id=other_member.id,
            content="restricted",
        ),
    )
    rejects(
        db,
        InternalNote(
            tenant_id=b.id,
            case_id=case.id,
            author_membership_id=member.id,
            content="restricted",
        ),
    )
    rejects(
        db,
        InternalNote(
            tenant_id=a.id,
            case_id=case.id,
            author_membership_id=uuid4(),
            content="restricted",
        ),
    )
    db.add(make(b.id, cb.id, ref=case.reference))
    db.flush()


def test_version_changes_and_direct_sql_guard(db, resources):
    _, _, _, contact, _, case = resources
    for field, value in [
        ("email", "updated@example.invalid"),
        ("verified", False),
        ("active", False),
    ]:
        old = contact.version
        setattr(contact, field, value)
        db.flush()
        assert contact.version == old + 1
    for field, value in [
        ("assigned_team", "other"),
        ("assigned_membership_id", None),
        ("status", "closed"),
        ("title", "Changed"),
        ("public_description", "Changed public"),
    ]:
        old = case.version
        setattr(case, field, value)
        db.flush()
        assert case.version == old + 1
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text("UPDATE contacts SET display_name = :v WHERE id = :id"),
                {"v": "No version", "id": contact.id},
            )


@pytest.mark.parametrize("kind", ["contact", "case"])
def test_independent_session_stale_update(engine, kind):
    tag = uuid4().hex
    tenant_id, contact_id, case_id = uuid4(), uuid4(), uuid4()
    try:
        with Session(engine) as seed:
            seed.add(Tenant(id=tenant_id, slug="concurrency-" + tag))
            seed.flush()
            seed.add(
                Contact(
                    id=contact_id,
                    tenant_id=tenant_id,
                    display_name="Example",
                    email="concurrency@example.invalid",
                )
            )
            seed.flush()
            seed.add(
                SupportCase(
                    id=case_id,
                    tenant_id=tenant_id,
                    reference="R-1",
                    contact_id=contact_id,
                    assigned_team="support",
                    title="Before",
                    public_description="Public",
                )
            )
            seed.commit()
        with Session(engine) as first, Session(engine) as second:
            model, key = (
                (Contact, contact_id) if kind == "contact" else (SupportCase, case_id)
            )
            a = first.get(model, key)
            b = second.get(model, key)
            if kind == "contact":
                a.email = "first@example.invalid"
                b.email = "second@example.invalid"
            else:
                a.title = "First"
                b.title = "Second"
            first.commit()
            with pytest.raises(StaleDataError):
                second.commit()
            second.rollback()
    finally:
        with Session(engine) as cleanup:
            cleanup.execute(
                delete(SupportCase).where(
                    SupportCase.id == case_id, SupportCase.tenant_id == tenant_id
                )
            )
            cleanup.execute(
                delete(Contact).where(
                    Contact.id == contact_id, Contact.tenant_id == tenant_id
                )
            )
            cleanup.execute(delete(Tenant).where(Tenant.id == tenant_id))
            cleanup.commit()


def test_upgrade_preserves_identity_data(db):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    schema = "intentlock_test_" + uuid4().hex
    connection = db.connection()
    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0002_identity_schema")
    identity = uuid4()
    connection.execute(
        text("INSERT INTO tenants (id, slug) VALUES (:id, :slug)"),
        {"id": identity, "slug": "synthetic-upgrade"},
    )
    user_id, membership_id = uuid4(), uuid4()
    connection.execute(
        text(
            "INSERT INTO users (id, login, password_hash) VALUES (:id, :login, :password_hash)"
        ),
        {"id": user_id, "login": "synthetic-user", "password_hash": "synthetic-hash"},
    )
    connection.execute(
        text(
            "INSERT INTO memberships (id, tenant_id, user_id, team) VALUES (:id, :tenant_id, :user_id, :team)"
        ),
        {
            "id": membership_id,
            "tenant_id": identity,
            "user_id": user_id,
            "team": "support",
        },
    )
    command.upgrade(config, "head")
    assert (
        connection.execute(
            text(
                "SELECT user_id FROM memberships WHERE id = :id AND tenant_id = :tenant_id"
            ),
            {"id": membership_id, "tenant_id": identity},
        ).scalar_one()
        == user_id
    )
    assert (
        connection.execute(
            text("SELECT slug FROM tenants WHERE id = :id"), {"id": identity}
        ).scalar_one()
        == "synthetic-upgrade"
    )
    assert {"contacts", "support_cases", "internal_notes"}.issubset(
        set(inspect(connection).get_table_names(schema=schema))
    )
    command.downgrade(config, "0002_identity_schema")
    assert (
        connection.execute(
            text("SELECT slug FROM tenants WHERE id = :id"), {"id": identity}
        ).scalar_one()
        == "synthetic-upgrade"
    )
    assert "contacts" not in inspect(connection).get_table_names(schema=schema)
