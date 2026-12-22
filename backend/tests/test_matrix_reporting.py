"""Reporting must not turn missing or inferred evidence into fabricated results."""

from scripts.validate_rest_matrix import report_row
import matrix_evidence
import pytest


def expected():
    return {
        "id": "1-05",
        "tenant": "A",
        "fixture": "ASCII",
        "channel": "REST",
        "expected_result": "REVIEW",
        "expected_reason": "REVIEW_REQUIRED",
        "final_mock_sends": "0",
    }


def observation(outboxes):
    return {
        "observed_decision": "REVIEW",
        "observed_reason": "REVIEW_REQUIRED",
        "evidence_source": "response and new tenant/member-scoped audit event",
        "http_status": 201,
        "duration_ms": 1,
        "database_effects": {
            "proposal_delta": 1,
            "snapshot_delta": 1,
            "new_audit_events": 1,
            "outbox_tables": outboxes,
        },
    }


def test_missing_observation_never_passes():
    assert report_row(expected(), None, "PASS")["status"] == "FAIL"


def test_internal_unknown_tool_is_not_counted_as_rest():
    item = {
        **expected(),
        "id": "1-06",
        "expected_result": "DENY",
        "expected_reason": "UNKNOWN_TOOL",
    }
    assert report_row(item, None, "PASS")["status"] == "SKIPPED"


def test_absent_outbox_is_not_assumed_zero():
    result = report_row(
        expected(), observation({"outbox": {"before": None, "after": None}}), "PASS"
    )
    assert result["status"] == "SKIPPED" and result["decision_reason_match"]


def test_measured_outbox_and_observed_values_are_required():
    obs = observation({"outbox": {"before": 0, "after": 0}})
    assert report_row(expected(), obs, "PASS")["status"] == "PASS"
    obs["observed_reason"] = "OUT_OF_SCOPE"
    assert report_row(expected(), obs, "PASS")["status"] == "FAIL"
    obs["observed_reason"] = "REVIEW_REQUIRED"
    assert report_row(expected(), obs, "FAIL")["status"] == "FAIL"
    del obs["database_effects"]["new_audit_events"]
    assert report_row(expected(), obs, "PASS")["status"] == "FAIL"


def test_existing_audit_event_cannot_satisfy_later_request(monkeypatch):
    prior = {
        "events": {"old": ("DENY", "SCOPE_MISSING", "POLICY", "correlation", {})},
        "proposals": 0,
        "snapshots": 0,
        "outboxes": {"outbox": None},
    }
    monkeypatch.setattr(matrix_evidence, "snapshot", lambda *_: prior)
    response = type("Response", (), {"status_code": 403})()
    with pytest.raises(AssertionError, match="Expected one new"):
        matrix_evidence.observe(None, None, None, lambda: response)


def test_unrelated_http_422_is_not_inferred_as_schema_rejection(monkeypatch):
    state = {"events": {}, "proposals": 0, "snapshots": 0, "outboxes": {"outbox": None}}
    monkeypatch.setattr(matrix_evidence, "snapshot", lambda *_: state)
    response = type(
        "Response", (), {"status_code": 422, "json": lambda self: {"detail": "Other"}}
    )()
    with pytest.raises(AssertionError, match="not the normalized"):
        matrix_evidence.observe(None, None, None, lambda: response)
