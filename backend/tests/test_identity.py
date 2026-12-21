from datetime import datetime, timedelta, timezone
import os
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Agent, AgentScope, Base, LoginSession, Membership, MembershipRole, Permission, Role, RolePermission, Tenant, User


@pytest.fixture
def db():
    url = os.environ.get("INTENTLOCK_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("INTENTLOCK_TEST_DATABASE_URL not configured")
    if not url.startswith("postgresql+psycopg://") or not urlsplit(url).path.lstrip("/").endswith("_test") or url == os.environ.get("DATABASE_URL"):
        pytest.fail("A distinct PostgreSQL database ending in _test is required")
    engine = create_engine(url)
    with engine.connect() as conn:
        outer = conn.begin()
        with Session(bind=conn, join_transaction_mode="create_savepoint") as session:
            yield session
        outer.rollback()
    engine.dispose()


@pytest.fixture
def identities(db):
    suffix = uuid4().hex
    a, b = Tenant(slug="north-" + suffix), Tenant(slug="south-" + suffix)
    u, v = User(login="a-" + suffix, password_hash="synthetic-hash"), User(login="b-" + suffix, password_hash="synthetic-hash")
    db.add_all([a,b,u,v])
    db.flush()
    m = Membership(tenant_id=a.id, user_id=u.id, team="support")
    role = Role(tenant_id=b.id, name="reviewer")
    agent = Agent(tenant_id=b.id, name="assistant")
    permission = Permission(name="test-" + suffix)
    db.add_all([m,role,agent,permission])
    db.flush()
    return a,b,u,v,m,role,agent,permission


def rejected(db, instance):
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(instance)
            db.flush()


def test_identity_tables_exist(db):
    assert set(Base.metadata.tables).issubset(set(inspect(db.connection()).get_table_names()))


def test_duplicate_login(db, identities):
    _,_,u,_,_,_,_,_ = identities
    rejected(db, User(login=u.login, password_hash="other-synthetic-hash"))


def test_duplicate_membership(db, identities):
    a,_,u,_,_,_,_,_ = identities
    rejected(db, Membership(tenant_id=a.id,user_id=u.id,team="support"))


def test_invalid_tenant_and_user(db, identities):
    _,_,u,_,_,_,_,_ = identities
    rejected(db, Membership(tenant_id=uuid4(),user_id=u.id,team="support"))
    rejected(db, Membership(tenant_id=uuid4(),user_id=uuid4(),team="support"))


def test_tenant_scoped_role_and_scope(db, identities):
    a,b,_,_,m,role,agent,permission=identities
    rejected(db, MembershipRole(tenant_id=a.id,membership_id=m.id,role_id=role.id))
    rejected(db, RolePermission(tenant_id=a.id,role_id=role.id,permission_id=permission.id))
    rejected(db, AgentScope(tenant_id=a.id,agent_id=agent.id,permission_id=permission.id))
    db.add_all([RolePermission(tenant_id=b.id,role_id=role.id,permission_id=permission.id),AgentScope(tenant_id=b.id,agent_id=agent.id,permission_id=permission.id)])
    db.flush()
    rejected(db, RolePermission(tenant_id=b.id,role_id=role.id,permission_id=uuid4()))
    rejected(db, AgentScope(tenant_id=b.id,agent_id=agent.id,permission_id=uuid4()))


def test_session_membership_ownership_and_expiry(db, identities):
    a,_,u,v,m,_,_,_=identities
    expiry=datetime.now(timezone.utc)+timedelta(hours=1)
    rejected(db, LoginSession(tenant_id=a.id,membership_id=m.id,user_id=v.id,token_digest=uuid4().hex,expires_at=expiry))
    rejected(db, LoginSession(tenant_id=a.id,membership_id=m.id,user_id=u.id,token_digest=uuid4().hex,expires_at=datetime.now(timezone.utc)-timedelta(days=1)))
    db.add(LoginSession(tenant_id=a.id,membership_id=m.id,user_id=u.id,token_digest=uuid4().hex,expires_at=expiry))
    db.flush()


def test_invalid_version(db, identities):
    a,_,_,v,_,_,_,_=identities
    rejected(db, Membership(tenant_id=a.id,user_id=v.id,team="support",version=0))



def test_fresh_schema_migration(db):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    schema = "intentlock_test_" + uuid4().hex
    connection = db.connection()
    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
    assert set(Base.metadata.tables).issubset(set(inspect(connection).get_table_names(schema=schema)))
    # The outer test transaction rolls back the schema and all of its contents.
