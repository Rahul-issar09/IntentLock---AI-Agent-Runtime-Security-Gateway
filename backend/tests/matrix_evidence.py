"""Collect redacted observations before comparing them with matrix expectations."""

import json
from time import perf_counter

from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from app.models import ActionProposal, AuditEvent, ProposalSnapshot


def snapshot(connection, tenant_id, member_id):
    with Session(bind=connection) as db:
        events = {
            row.id: (
                row.decision,
                row.reason_code,
                row.category,
                row.correlation_id,
                row.safe_metadata,
            )
            for row in db.scalars(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_id,
                    AuditEvent.actor_membership_id == member_id,
                )
            )
        }
        proposals = db.scalar(
            select(func.count())
            .select_from(ActionProposal)
            .where(ActionProposal.tenant_id == tenant_id)
        )
        snapshots = db.scalar(
            select(func.count())
            .select_from(ProposalSnapshot)
            .where(ProposalSnapshot.tenant_id == tenant_id)
        )
        outboxes = {}
        inspector = inspect(connection)
        for table in ("outbox", "mock_outbox"):
            outboxes[table] = (
                db.scalar(text(f'SELECT count(*) FROM "{table}"'))
                if inspector.has_table(table)
                else None
            )
        return {
            "events": events,
            "proposals": proposals,
            "snapshots": snapshots,
            "outboxes": outboxes,
        }


def observe(connection, tenant_id, member_id, invoke):
    before = snapshot(connection, tenant_id, member_id)
    started = perf_counter()
    response = invoke()
    elapsed = round((perf_counter() - started) * 1000, 3)
    after = snapshot(connection, tenant_id, member_id)
    fresh = [
        event
        for event_id, event in after["events"].items()
        if event_id not in before["events"]
    ]
    if len(fresh) == 1:
        decision, reason, category, correlation_id, metadata = fresh[0]
        if correlation_id is None:
            raise AssertionError("New audit event has no correlation identifier")
        if "PRIVATE_TEST_42" in json.dumps(metadata) or "@" in json.dumps(metadata):
            raise AssertionError("Audit metadata contains restricted synthetic data")
        source = "new tenant/member-scoped audit event"
        if response.status_code == 201:
            body = response.json()
            if body.get("decision") != decision or body.get("reason") != reason:
                raise AssertionError("Response and new audit event disagree")
            source = "response and new tenant/member-scoped audit event"
    elif not fresh and response.status_code == 422:
        if response.json() != {"detail": "Invalid request"}:
            raise AssertionError("HTTP 422 was not the normalized schema rejection")
        decision, reason, category = "REJECT", "INVALID_SCHEMA", None
        source = "inferred from generic HTTP 422"
    else:
        raise AssertionError(
            "Expected one new request audit event or a schema rejection"
        )
    effects = {
        "proposal_delta": after["proposals"] - before["proposals"],
        "snapshot_delta": after["snapshots"] - before["snapshots"],
        "new_audit_events": len(fresh),
        "audit_category": category,
        "outbox_tables": {
            name: {"before": before["outboxes"][name], "after": after["outboxes"][name]}
            for name in before["outboxes"]
        },
    }
    return response, {
        "http_status": response.status_code,
        "observed_decision": decision,
        "observed_reason": reason,
        "evidence_source": source,
        "duration_ms": elapsed,
        "database_effects": effects,
    }


def record(record_property, scenario, observation):
    record_property(
        "matrix_observation", json.dumps({"scenario_id": scenario, **observation})
    )
