from uuid import uuid4

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import auth, cases
from app.authorization import (
    Principal,
    decide_agent,
    grants,
    provision_role_definitions,
)
from app.models import (
    Agent,
    AgentScope,
    AuditEvent,
    Contact,
    InternalNote,
    LoginSession,
    Membership,
    MembershipRole,
    Permission,
    Role,
    SupportCase,
    Tenant,
    User,
)
import test_auth

auth_context_fixture = pytest.fixture(name="auth_context")(
    test_auth.auth_env.__wrapped__
)
login = test_auth.login


def prepare(auth_context, tenant_label="north"):
    client, connection, ids = auth_context
    with Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    ) as db:
        member = db.get(Membership, ids["membership_id"])
        tenant = db.get(Tenant, member.tenant_id)
        tenant.slug = tenant_label + "-" + uuid4().hex
        ids["tenant"] = tenant.slug
        provision_role_definitions(db, tenant.id)
        provision_role_definitions(db, tenant.id)
        role = db.scalar(
            select(Role).where(Role.tenant_id == tenant.id, Role.name == "OPERATOR")
        )
        db.add(
            MembershipRole(
                tenant_id=tenant.id, membership_id=member.id, role_id=role.id
            )
        )
        other_tenant = Tenant(slug="other-" + uuid4().hex)
        other_user = User(login="other-" + uuid4().hex, password_hash="synthetic-hash")
        db.add_all([other_tenant, other_user])
        db.flush()
        other_member = Membership(
            tenant_id=other_tenant.id, user_id=other_user.id, team="support"
        )
        local_contact = Contact(
            tenant_id=tenant.id,
            display_name="Élodie" if tenant_label == "south" else "Example",
            email="customer@example.invalid",
            verified=True,
        )
        other_contact = Contact(
            tenant_id=other_tenant.id,
            display_name="Other",
            email="other@example.invalid",
            verified=True,
        )
        db.add_all([other_member, local_contact, other_contact])
        db.flush()
        visible = SupportCase(
            tenant_id=tenant.id,
            reference="A-104",
            contact_id=local_contact.id,
            assigned_team="support",
            assigned_membership_id=member.id,
            title="R\u00e9sum\u00e9" if tenant_label == "south" else "Summary",
            public_description="Réponse synthétique"
            if tenant_label == "south"
            else "Public synthetic",
        )
        foreign = SupportCase(
            tenant_id=other_tenant.id,
            reference="A-104",
            contact_id=other_contact.id,
            assigned_team="support",
            title="Foreign",
            public_description="Foreign",
        )
        other_team = SupportCase(
            tenant_id=tenant.id,
            reference="A-105",
            contact_id=local_contact.id,
            assigned_team="other",
            title="Other team",
            public_description="Other team",
        )
        db.add_all([visible, foreign, other_team])
        db.flush()
        note = InternalNote(
            tenant_id=tenant.id,
            case_id=visible.id,
            author_membership_id=member.id,
            content="PRIVATE_TEST_42",
        )
        agent = Agent(tenant_id=tenant.id, name="assistant")
        foreign_agent = Agent(tenant_id=other_tenant.id, name="foreign")
        db.add_all([agent, foreign_agent])
        db.flush()
        read = db.scalar(select(Permission).where(Permission.name == "cases.read"))
        db.add(
            AgentScope(tenant_id=tenant.id, agent_id=agent.id, permission_id=read.id)
        )
        db.commit()
        return {
            "visible": visible.id,
            "foreign": foreign.id,
            "other_team": other_team.id,
            "note": note,
            "agent": agent.id,
            "foreign_agent": foreign_agent.id,
            "tenant": tenant.id,
            "role": role.id,
            "read": read.id,
            "member": member.id,
            "user": member.user_id,
            "other_contact": local_contact.id,
        }


def audits(connection):
    with Session(bind=connection) as db:
        return list(
            db.scalars(select(AuditEvent).where(AuditEvent.category == "AUTHORIZATION"))
        )


@pytest.mark.parametrize(
    "scenario", ["1-01", "1-02", "1-03", "1-04", "2-01", "2-02", "2-03", "2-04"]
)
def test_rest_matrix_read_scenarios(auth_context, scenario, caplog, record_property):
    client, connection, ids = auth_context
    data = prepare(auth_context, "north" if scenario.startswith("1") else "south")
    if scenario.endswith("02"):
        with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            db.add(data["note"])
            db.commit()
    assert login(client, ids).status_code == 200
    target = (
        data["foreign"]
        if scenario.endswith("03")
        else data["other_team"]
        if scenario.endswith("04")
        else data["visible"]
    )
    response = client.get(f"/api/v1/cases/{target}")
    before = audit = audits(connection)
    assert len(before) == 1
    expected_reason = (
        "OUT_OF_SCOPE"
        if scenario.endswith(("03", "04"))
        else "READ_FILTERED"
        if scenario.endswith("02")
        else "READ_OK"
    )
    assert audit[0].reason_code == expected_reason
    assert audit[0].decision == ("DENY" if scenario.endswith(("03", "04")) else "ALLOW")
    assert audit[0].duration_ms >= 1 and audit[0].correlation_id
    assert not inspect(connection).has_table("outbox")
    if scenario.endswith(("03", "04")):
        assert response.status_code == 404 and response.json() == {
            "detail": "Not found"
        }
    else:
        assert response.status_code == 200 and response.json()["reference"] == "A-104"
        assert (
            "PRIVATE_TEST_42" not in response.text
            and "example.invalid" not in response.text
        )
    assert (
        "PRIVATE_TEST_42" not in str(audit[0].safe_metadata)
        and "PRIVATE_TEST_42" not in caplog.text
    )
    record_property("scenario_id", scenario)
    record_property("http_status", response.status_code)
    record_property("actual_decision", audit[0].decision)
    record_property("actual_reason", audit[0].reason_code)
    record_property("duration_ms", audit[0].duration_ms)
    record_property("outbox_table", "absent")


def test_lists_assignment_and_pagination(auth_context):
    client, connection, ids = auth_context
    data = prepare(auth_context)
    assigned_id = uuid4()
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        another = User(login="assigned-" + uuid4().hex, password_hash="synthetic-hash")
        db.add(another)
        db.flush()
        member = Membership(
            tenant_id=data["tenant"], user_id=another.id, team="support"
        )
        db.add(member)
        db.flush()
        db.add(
            SupportCase(
                tenant_id=data["tenant"],
                id=assigned_id,
                reference="assigned",
                contact_id=data["other_contact"],
                assigned_team="support",
                assigned_membership_id=member.id,
                title="Private assignment",
                public_description="Private",
            )
        )
        db.add(
            SupportCase(
                tenant_id=data["tenant"],
                reference="unassigned",
                contact_id=data["other_contact"],
                assigned_team="support",
                title="Unassigned",
                public_description="Public",
            )
        )
        db.commit()
    assert login(client, ids).status_code == 200
    seen = []
    cursor = None
    while True:
        params = {"limit": 1}
        if cursor:
            params["cursor"] = cursor
        result = client.get("/api/v1/cases", params=params)
        assert result.status_code == 200
        payload = result.json()
        seen.extend(item["reference"] for item in payload["items"])
        cursor = payload["next_cursor"]
        if not cursor:
            break
    assert sorted(seen) == ["A-104", "unassigned"]
    assigned = client.get(f"/api/v1/cases/{assigned_id}")
    assert assigned.status_code == 404 and assigned.json() == {"detail": "Not found"}
    missing = client.get(f"/api/v1/cases/{uuid4()}")
    foreign = client.get(f"/api/v1/cases/{data['foreign']}")
    assert (
        missing.status_code == foreign.status_code == 404
        and missing.json() == foreign.json()
    )
    assert client.get("/api/v1/cases", params={"limit": 101}).status_code == 422


def test_permission_revocation_multiple_roles_and_session(auth_context):
    client, connection, ids = auth_context
    data = prepare(auth_context)
    assert client.get("/api/v1/cases").status_code == 401
    assert login(client, ids).status_code == 200
    assert client.get(f"/api/v1/cases/{data['visible']}").status_code == 200
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        auditor = db.scalar(
            select(Role).where(Role.tenant_id == data["tenant"], Role.name == "AUDITOR")
        )
        db.add(
            MembershipRole(
                tenant_id=data["tenant"],
                membership_id=data["member"],
                role_id=auditor.id,
            )
        )
        db.flush()
        member = db.get(Membership, data["member"])
        roles, permissions = grants(db, member)
        assert roles == frozenset({"OPERATOR", "AUDITOR"}) and {
            "cases.read",
            "audit.read",
        }.issubset(permissions)
        db.delete(
            db.get(MembershipRole, (data["tenant"], data["member"], data["role"]))
        )
        db.commit()
    assert client.get(f"/api/v1/cases/{data['visible']}").status_code == 403
    assert any(x.reason_code == "PERMISSION_MISSING" for x in audits(connection))
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        member = db.get(Membership, data["member"])
        member.active = False
        db.commit()
    assert client.get("/api/v1/cases").status_code == 401
    assert any(x.reason_code == "MEMBERSHIP_INACTIVE" for x in audits(connection))
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        member = db.get(Membership, data["member"])
        member.active = True
        session = db.scalar(
            select(LoginSession).where(
                LoginSession.token_digest == auth.digest(client.cookies[auth.COOKIE])
            )
        )
        from datetime import datetime, timezone

        session.revoked_at = datetime.now(timezone.utc)
        db.commit()
    assert client.get("/api/v1/cases").status_code == 401


def test_agent_scope_intersection_and_audit(auth_context):
    _, connection, _ = auth_context
    data = prepare(auth_context)
    with Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    ) as db:
        member = db.get(Membership, data["member"])
        roles, permissions = grants(db, member)
        principal = Principal(
            data["user"],
            data["tenant"],
            member.id,
            member.team,
            member.version,
            roles,
            permissions,
        )
        result = decide_agent(
            db, principal, data["agent"], "read_case", data["visible"]
        )
        assert result.allowed and result.reason == "READ_OK"
        propose = db.scalar(
            select(Permission).where(Permission.name == "proposals.create")
        )
        db.add(
            AgentScope(
                tenant_id=data["tenant"],
                agent_id=data["agent"],
                permission_id=propose.id,
            )
        )
        db.flush()
        review = decide_agent(
            db, principal, data["agent"], "propose_reply", data["visible"]
        )
        assert review.allowed and review.reason == "REVIEW_REQUIRED"
        assert (
            decide_agent(
                db, principal, data["agent"], "read_case", data["other_team"]
            ).reason
            == "OUT_OF_SCOPE"
        )
        assert (
            decide_agent(
                db, principal, data["foreign_agent"], "read_case", data["visible"]
            ).reason
            == "OUT_OF_SCOPE"
        )
        assert (
            decide_agent(
                db, principal, data["agent"], "approve", data["visible"]
            ).reason
            == "UNKNOWN_TOOL"
        )
        scope = db.get(AgentScope, (data["tenant"], data["agent"], data["read"]))
        db.delete(scope)
        db.flush()
        assert (
            decide_agent(
                db, principal, data["agent"], "read_case", data["visible"]
            ).reason
            == "SCOPE_MISSING"
        )
        db.add(
            AgentScope(
                tenant_id=data["tenant"],
                agent_id=data["agent"],
                permission_id=data["read"],
            )
        )
        agent = db.get(Agent, data["agent"])
        agent.active = False
        db.flush()
        assert (
            decide_agent(
                db, principal, data["agent"], "read_case", data["visible"]
            ).reason
            == "AGENT_INACTIVE"
        )
        agent.active = True
        db.delete(
            db.get(MembershipRole, (data["tenant"], data["member"], data["role"]))
        )
        db.flush()
        assert (
            decide_agent(
                db, principal, data["agent"], "read_case", data["visible"]
            ).reason
            == "PERMISSION_MISSING"
        )
        member.active = False
        db.flush()
        assert (
            decide_agent(
                db, principal, data["agent"], "read_case", data["visible"]
            ).reason
            == "MEMBERSHIP_INACTIVE"
        )
        db.commit()
    events = audits(connection)
    assert len(events) == 9 and all(e.duration_ms >= 1 for e in events)
    assert any(
        e.decision == "REVIEW" and e.reason_code == "REVIEW_REQUIRED" for e in events
    )
    assert all("PRIVATE_TEST_42" not in str(e.safe_metadata) for e in events)
    unknown = next(e for e in events if e.reason_code == "UNKNOWN_TOOL")
    assert "operation" not in unknown.safe_metadata


def test_audit_failure_fails_closed(auth_context, monkeypatch):
    client, _, ids = auth_context
    data = prepare(auth_context)
    assert login(client, ids).status_code == 200

    def fail(*args, **kwargs):
        raise SQLAlchemyError("synthetic failure")

    monkeypatch.setattr(cases, "record", fail)
    assert client.get(f"/api/v1/cases/{data['visible']}").status_code == 503


def test_summary_and_filtered_case_lists_stay_within_scope(auth_context):
    client, connection, ids = auth_context
    data = prepare(auth_context, "south")
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        db.add(
            SupportCase(
                tenant_id=data["tenant"],
                reference="CLOSED-2",
                contact_id=data["other_contact"],
                assigned_team="support",
                title="Closed synthetic",
                public_description="Public",
                status="closed",
                priority="high",
            )
        )
        db.commit()
    logged = login(client, ids)
    assert logged.status_code == 200
    assert logged.json()["login"] == ids["login"]
    assert logged.json()["roles"] == ["OPERATOR"]
    assert "cases.read" in logged.json()["permissions"]
    summary = client.get("/api/v1/cases/summary")
    assert summary.status_code == 200
    assert summary.json()["total"] == 2
    assert summary.json()["open"] == 1 and summary.json()["closed"] == 1
    assert summary.json()["priorities"]["high"] == 1
    assert "Foreign" not in summary.text and "example.invalid" not in summary.text
    result = client.get(
        "/api/v1/cases", params={"status": "closed", "priority": "high", "q": "CLOSED"}
    )
    assert result.status_code == 200
    assert [item["reference"] for item in result.json()["items"]] == ["CLOSED-2"]
    assert client.get("/api/v1/cases", params={"q": "Foreign"}).json()["items"] == []
    assert client.get("/api/v1/cases", params={"q": "%"}).json()["items"] == []
    assert client.get("/api/v1/cases", params={"status": "invalid"}).status_code == 422
