"""Bounded two-connection PostgreSQL tests for execution-time locks."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from time import monotonic, sleep
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.execution_revalidation import revalidate_and_continue
from app.models import ActionProposal
from test_execution_revalidation import identity, make_approved


@pytest.fixture
def isolated_execution(request):
    url = os.environ.get("INTENTLOCK_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("INTENTLOCK_TEST_DATABASE_URL not configured")
    if (
        not url.startswith("postgresql+psycopg://")
        or not urlsplit(url).path.lstrip("/").endswith("_test")
        or url == os.environ.get("DATABASE_URL")
    ):
        pytest.fail("A distinct PostgreSQL test database is required")
    schema = "intentlock_execution_race_" + uuid4().hex
    admin = create_engine(url)
    engine = None
    created = False
    try:
        with admin.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        engine = create_engine(
            url,
            pool_size=5,
            connect_args={"options": f"-csearch_path={schema},pg_catalog"},
        )
        with engine.begin() as connection:
            connection.execute(
                text(f'CREATE TABLE "{schema}".test_clock (instant timestamptz)')
            )
            connection.execute(text(f'INSERT INTO "{schema}".test_clock VALUES (NULL)'))
            connection.execute(
                text(f'''CREATE FUNCTION "{schema}".clock_timestamp() RETURNS timestamptz
                LANGUAGE SQL VOLATILE AS 'SELECT coalesce(instant, pg_catalog.clock_timestamp()) FROM "{schema}".test_clock' ''')
            )
            config = Config("alembic.ini")
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        with Session(engine, expire_on_commit=False) as db:
            data = make_approved(db, getattr(request, "param", True))
        yield engine, schema, data
    finally:
        if engine is not None:
            engine.dispose()
        if created:
            with admin.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.mark.parametrize(
    "kind", ["contact", "policy", "policy_revision", "reviewer_role"]
)
def test_conflicting_mutations_wait_for_guarded_continuation(isolated_execution, kind):
    engine, _, data = isolated_execution
    entered, attempted = Event(), Event()

    def guarded():
        with Session(engine) as db:

            def continuation(_session, _view):
                entered.set()
                if not attempted.wait(8):
                    raise RuntimeError("Synthetic mutation did not finish")

            return revalidate_and_continue(
                db, identity(data), data["proposal"], continuation
            )

    def mutation():
        if not entered.wait(8):
            raise RuntimeError("Guarded continuation was not reached")
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL lock_timeout = '400ms'"))
                if kind == "contact":
                    connection.execute(
                        text(
                            "UPDATE contacts SET verified=false, version=version+1 WHERE id=:id"
                        ),
                        {"id": data["contact"]},
                    )
                elif kind == "policy":
                    connection.execute(
                        text("UPDATE security_policies SET active=false WHERE id=:id"),
                        {"id": data["policy"]},
                    )
                elif kind == "policy_revision":
                    connection.execute(
                        text("""INSERT INTO security_policies
                        (id,tenant_id,author_membership_id,name,description,revision,configuration,active)
                        VALUES (:id,:tenant,:member,'synthetic','synthetic',2,CAST(:configuration AS jsonb),false)"""),
                        {
                            "id": uuid4(),
                            "tenant": data["tenant"],
                            "member": data["requester"],
                            "configuration": json.dumps(
                                {
                                    "allowed_tools": ["read_case", "propose_reply"],
                                    "require_review": True,
                                }
                            ),
                        },
                    )
                else:
                    connection.execute(
                        text(
                            "DELETE FROM membership_roles WHERE tenant_id=:tenant AND membership_id=:member AND role_id=:role"
                        ),
                        {
                            "tenant": data["tenant"],
                            "member": data["reviewer"],
                            "role": data["reviewer_role"],
                        },
                    )
        except DBAPIError as exc:
            return getattr(exc.orig, "sqlstate", None)
        finally:
            attempted.set()
        return "unexpected success"

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(guarded), pool.submit(mutation)
        assert b.result(timeout=15) == "55P03"
        assert a.result(timeout=15) is None


def wait_until_blocked(observer, pid):
    deadline = monotonic() + 8
    while monotonic() < deadline:
        if observer.scalar(
            text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"), {"pid": pid}
        ):
            return
        sleep(0.025)
    raise AssertionError("Execution did not wait on the expected database lock")


@pytest.mark.parametrize(
    "kind,expected",
    [
        ("contact", "CONTACT_CHANGED"),
        ("policy", "POLICY_CHANGED"),
        ("reviewer_role", "REVIEWER_FORBIDDEN"),
    ],
)
def test_revalidation_observes_mutation_committed_during_lock_wait(
    isolated_execution, kind, expected
):
    engine, _, data = isolated_execution
    started = Event()
    backend_pid = []
    with engine.connect() as holder:
        transaction = holder.begin()
        if kind == "contact":
            holder.execute(
                text(
                    "UPDATE contacts SET verified=false,version=version+1 WHERE id=:id"
                ),
                {"id": data["contact"]},
            )
        elif kind == "policy":
            holder.execute(
                text("UPDATE security_policies SET active=false WHERE id=:id"),
                {"id": data["policy"]},
            )
            holder.execute(
                text("""INSERT INTO security_policies
                (id,tenant_id,author_membership_id,name,description,revision,configuration,active)
                VALUES (:id,:tenant,:member,'synthetic','synthetic',2,
                        CAST(:configuration AS jsonb),true)"""),
                {
                    "id": uuid4(),
                    "tenant": data["tenant"],
                    "member": data["requester"],
                    "configuration": json.dumps(
                        {
                            "allowed_tools": ["read_case", "propose_reply"],
                            "require_review": True,
                        }
                    ),
                },
            )
        else:
            holder.execute(
                text(
                    "DELETE FROM membership_roles WHERE tenant_id=:tenant AND membership_id=:member AND role_id=:role"
                ),
                {
                    "tenant": data["tenant"],
                    "member": data["reviewer"],
                    "role": data["reviewer_role"],
                },
            )

        def guarded():
            with engine.connect() as connection:
                backend_pid.append(connection.scalar(text("SELECT pg_backend_pid()")))
                connection.commit()
                with Session(bind=connection) as db:
                    started.set()
                    return revalidate_and_continue(
                        db,
                        identity(data),
                        data["proposal"],
                        lambda *_: pytest.fail("must not continue"),
                    )

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(guarded)
            assert started.wait(8)
            with engine.connect() as observer:
                wait_until_blocked(observer, backend_pid[0])
            transaction.commit()
            result = future.result(timeout=15)
        assert result.reason == expected


def test_expiry_is_rechecked_after_waiting_for_a_resource_lock(isolated_execution):
    engine, schema, data = isolated_execution
    with engine.begin() as connection:
        deadline = connection.scalar(
            select(ActionProposal.expires_at).where(
                ActionProposal.id == data["proposal"]
            )
        )
        connection.execute(
            text(f'UPDATE "{schema}".test_clock SET instant=:instant'),
            {"instant": deadline - timedelta(minutes=1)},
        )
    started, backend_pid = Event(), []
    with engine.connect() as holder:
        transaction = holder.begin()
        holder.execute(
            text("SELECT id FROM contacts WHERE id=:id FOR UPDATE"),
            {"id": data["contact"]},
        )

        def guarded():
            with engine.connect() as connection:
                connection.execute(text(f'SET search_path TO pg_catalog,"{schema}"'))
                connection.execute(text(f'SET search_path TO "{schema}",pg_catalog'))
                backend_pid.append(connection.scalar(text("SELECT pg_backend_pid()")))
                connection.commit()
                with Session(bind=connection) as db:
                    started.set()
                    return revalidate_and_continue(
                        db,
                        identity(data),
                        data["proposal"],
                        lambda *_: pytest.fail("must not continue"),
                    )

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(guarded)
            assert started.wait(8)
            with engine.connect() as observer:
                wait_until_blocked(observer, backend_pid[0])
            with engine.begin() as clock:
                clock.execute(
                    text(f'UPDATE "{schema}".test_clock SET instant=:deadline'),
                    {"deadline": deadline},
                )
                assert (
                    clock.scalar(text(f'SELECT "{schema}".clock_timestamp()'))
                    == deadline
                )
            transaction.commit()
            outcome = future.result(timeout=15)
        assert (outcome.decision, outcome.reason) == ("EXPIRED", "EXPIRED")
    with engine.connect() as connection:
        assert (
            connection.scalar(
                select(ActionProposal.status).where(
                    ActionProposal.id == data["proposal"]
                )
            )
            == "EXPIRED"
        )


def test_expiry_during_continuation_rolls_back_effect_and_success_audit(
    isolated_execution,
):
    from app.models import AuditEvent

    engine, schema, data = isolated_execution
    with engine.begin() as connection:
        deadline = connection.scalar(
            select(ActionProposal.expires_at).where(
                ActionProposal.id == data["proposal"]
            )
        )
        connection.execute(
            text(f'UPDATE "{schema}".test_clock SET instant=:instant'),
            {"instant": deadline - timedelta(minutes=1)},
        )
        connection.execute(text(f'CREATE TABLE "{schema}".test_effect (value integer)'))
    entered, advanced = Event(), Event()

    def guarded():
        with engine.connect() as connection:
            connection.execute(text(f'SET search_path TO pg_catalog,"{schema}"'))
            connection.execute(text(f'SET search_path TO "{schema}",pg_catalog'))
            connection.commit()
            with Session(bind=connection) as db:

                def continuation(session, _view):
                    session.execute(text("INSERT INTO test_effect VALUES (1)"))
                    entered.set()
                    if not advanced.wait(8):
                        raise RuntimeError("Synthetic clock was not advanced")

                return revalidate_and_continue(
                    db, identity(data), data["proposal"], continuation
                )

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(guarded)
        assert entered.wait(8)
        with engine.begin() as connection:
            connection.execute(
                text(f'UPDATE "{schema}".test_clock SET instant=:deadline'),
                {"deadline": deadline},
            )
        advanced.set()
        result = future.result(timeout=15)
    assert (result.decision, result.reason) == ("EXPIRED", "EXPIRED")
    with engine.connect() as connection:
        assert (
            connection.scalar(text(f'SELECT count(*) FROM "{schema}".test_effect')) == 0
        )
        reasons = list(
            connection.scalars(
                select(AuditEvent.reason_code).where(
                    AuditEvent.tenant_id == data["tenant"],
                    AuditEvent.category == "EXECUTION",
                )
            )
        )
        assert reasons == ["EXPIRED"]
