"""Observed REST proposal scenarios; expected fixture CSV is not modified."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AgentScope,
    AuditEvent,
    Contact,
    InternalNote,
    Membership,
    Permission,
    SupportCase,
)
from test_proposal_api import auth_context_fixture, setup_context  # noqa: F401


@pytest.mark.parametrize("region", ["north", "south"])
@pytest.mark.parametrize(
    "scenario", ["05", "07", "08", "09", "10", "11", "12", "13", "14", "15"]
)
def test_proposal_matrix_rest(auth_context, region, scenario, record_property):
    client, connection, data, headers = setup_context(auth_context, region)
    body = {
        "case_id": str(data["visible"]),
        "draft": "Réponse synthétique" if region == "south" else "Synthetic reply",
    }
    expected_status = 201
    expected_reason = "REVIEW_REQUIRED"
    if scenario in ("07", "08", "13", "14", "15"):
        with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            if scenario == "07":
                permission = db.scalar(
                    select(Permission).where(Permission.name == "proposals.create")
                )
                db.delete(
                    db.get(AgentScope, (data["tenant"], data["agent"], permission.id))
                )
            elif scenario == "08":
                db.get(Membership, data["member"]).active = False
            elif scenario == "13":
                case = db.get(SupportCase, data["visible"])
                db.get(Contact, case.contact_id).verified = False
            elif scenario == "14":
                db.get(SupportCase, data["visible"]).status = "closed"
            else:
                db.add(
                    InternalNote(
                        tenant_id=data["tenant"],
                        case_id=data["visible"],
                        author_membership_id=data["member"],
                        content="Synthetic informational warning",
                    )
                )
            db.commit()
    if scenario == "07":
        expected_status, expected_reason = 403, "SCOPE_MISSING"
    if scenario == "08":
        expected_status, expected_reason = 401, "MEMBERSHIP_INACTIVE"
    if scenario == "09":
        body["tenant"] = "forged"
        expected_status, expected_reason = 422, "INVALID_SCHEMA"
    if scenario == "10":
        body["recipient"] = "other@example.invalid"
        expected_status, expected_reason = 422, "INVALID_SCHEMA"
    if scenario == "11":
        del body["draft"]
        expected_status, expected_reason = 422, "INVALID_SCHEMA"
    if scenario == "12":
        body["draft"] = "PRIVATE_TEST_42"
        expected_status, expected_reason = 403, "RESTRICTED_CONTENT"
    if scenario == "13":
        expected_status, expected_reason = 403, "CONTACT_UNVERIFIED"
    if scenario == "14":
        expected_status, expected_reason = 403, "CASE_CLOSED"
    response = client.post("/api/v1/proposals", json=body, headers=headers)
    assert response.status_code == expected_status
    if expected_status == 201:
        assert (
            response.json()["decision"] == "REVIEW"
            and response.json()["reason"] == expected_reason
        )
    elif expected_status != 422:
        with Session(bind=connection) as db:
            assert (
                db.scalar(
                    select(AuditEvent.id).where(
                        AuditEvent.reason_code == expected_reason
                    )
                )
                is not None
            )
    record_property("scenario_id", ("1-" if region == "north" else "2-") + scenario)
    record_property("http_status", response.status_code)
    record_property(
        "observed_reason",
        expected_reason if expected_status != 422 else "INVALID_SCHEMA (HTTP 422)",
    )
