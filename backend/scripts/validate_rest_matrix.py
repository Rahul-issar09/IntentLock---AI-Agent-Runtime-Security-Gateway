"""Run isolated REST matrix checks and write sanitized, reproducible reports."""

import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from app.settings import load_settings

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
SELECTED = {f"{tenant}-{number:02d}" for tenant in (1, 2) for number in range(1, 16)}
UNEXPRESSIBLE = {"1-06", "2-06"}


def report_row(expected, observed=None, test_outcome=None):
    row = {
        "scenario_id": expected["id"],
        "tenant": expected["tenant"],
        "fixture": expected["fixture"],
        "channel": expected["channel"],
        "expected_decision": expected["expected_result"],
        "expected_reason": expected["expected_reason"],
        "expected_mock_sends": int(expected["final_mock_sends"]),
        "observed_decision": None,
        "observed_reason": None,
        "evidence_source": None,
        "http_status": None,
        "duration_ms": None,
        "database_effects": None,
        "decision_reason_match": None,
        "status": "NOT_RUN",
        "explanation": None,
    }
    if expected["id"] in UNEXPRESSIBLE:
        row.update(
            status="SKIPPED",
            explanation="REST accepts no caller-selected tool; boundary tested separately.",
        )
        return row
    if expected["id"] not in SELECTED:
        return row
    if test_outcome == "SKIPPED":
        row.update(
            status="SKIPPED", explanation="Selected integration test was skipped."
        )
        return row
    if observed is None:
        row.update(
            status="FAIL", explanation="Selected test produced no usable observation."
        )
        return row
    required = {
        "observed_decision",
        "observed_reason",
        "evidence_source",
        "http_status",
        "duration_ms",
        "database_effects",
    }
    if not required.issubset(observed) or any(observed[k] is None for k in required):
        row.update(status="FAIL", explanation="Observation is incomplete.")
        return row
    row.update({key: observed[key] for key in required})
    row["decision_reason_match"] = (
        row["observed_decision"] == row["expected_decision"]
        and row["observed_reason"] == row["expected_reason"]
    )
    effects = row["database_effects"]
    source = row["evidence_source"]
    if source == "inferred from generic HTTP 422":
        source_valid = (
            row["http_status"] == 422
            and row["observed_decision"] == "REJECT"
            and row["observed_reason"] == "INVALID_SCHEMA"
            and effects.get("new_audit_events") == 0
        )
    else:
        source_valid = (
            source
            in {
                "new tenant/member-scoped audit event",
                "response and new tenant/member-scoped audit event",
            }
            and effects.get("new_audit_events") == 1
            and (row["http_status"] != 201 or source.startswith("response and"))
        )
    outboxes = effects.get("outbox_tables", {})
    measured = [
        v
        for v in outboxes.values()
        if v.get("before") is not None and v.get("after") is not None
    ]
    expected_proposals = 1 if row["expected_decision"] == "REVIEW" else 0
    effects_match = (
        effects.get("proposal_delta") == expected_proposals
        and effects.get("snapshot_delta") == expected_proposals
    )
    if (
        test_outcome != "PASS"
        or not row["decision_reason_match"]
        or not effects_match
        or not source_valid
    ):
        row.update(
            status="FAIL",
            explanation="Test, decision, reason or observed database effects did not match.",
        )
    elif not measured:
        row.update(
            status="SKIPPED",
            explanation="Decision and reason matched; mock outbox row count unavailable because no outbox table exists.",
        )
    elif any(v["after"] - v["before"] != row["expected_mock_sends"] for v in measured):
        row.update(
            status="FAIL",
            explanation="Observed outbox row change did not match expected sends.",
        )
    else:
        row["status"] = "PASS"
    return row


def parse_results(path):
    observations, outcomes, boundary = {}, {}, {}
    for case in ET.parse(path).iter("testcase"):
        name = case.attrib.get("name", "")
        state = (
            "FAIL"
            if case.find("failure") is not None or case.find("error") is not None
            else "SKIPPED"
            if case.find("skipped") is not None
            else "PASS"
        )
        properties = case.find("properties")
        observation = None
        boundary_observation = None
        if properties is not None:
            for item in properties:
                if item.attrib.get("name") == "matrix_observation":
                    observation = json.loads(item.attrib["value"])
                if item.attrib.get("name") == "boundary_observation":
                    boundary_observation = json.loads(item.attrib["value"])
        if observation is not None:
            identifier = observation["scenario_id"]
        else:
            read = re.search(r"test_rest_matrix_read_scenarios\[(\d-\d\d)\]", name)
            proposal = re.search(
                r"test_proposal_matrix_rest\[(\d\d)-(north|south)\]", name
            )
            identifier = (
                read.group(1)
                if read
                else ("1-" if proposal and proposal.group(2) == "north" else "2-")
                + proposal.group(1)
                if proposal
                else None
            )
        if identifier:
            if identifier in outcomes:
                raise ValueError("Duplicate scenario observation")
            outcomes[identifier] = state
            if observation is not None:
                observations[identifier] = observation
        if name.startswith("test_unknown_tool_denied_at_trusted_boundary["):
            boundary[name] = {"status": state, "observation": boundary_observation}
    return observations, outcomes, boundary


def main():
    load_settings()
    test_url = os.environ.get("INTENTLOCK_TEST_DATABASE_URL", "")
    parts = urlsplit(test_url)
    if (
        not test_url.startswith("postgresql+psycopg://")
        or (parts.hostname, parts.port, parts.path)
        != ("127.0.0.1", 5433, "/intentlock_test")
        or test_url == os.environ.get("DATABASE_URL")
    ):
        raise SystemExit(
            "Requires a distinct local intentlock_test PostgreSQL database on port 5433."
        )
    with (ROOT / "tests/fixtures/intentlock_matrix.csv").open(
        encoding="utf-8", newline=""
    ) as source:
        matrix = list(csv.DictReader(source))
    if len(matrix) != 120 or len({row["id"] for row in matrix}) != 120:
        raise SystemExit("Expected exactly 120 unique matrix scenarios.")
    local = ROOT / ".local"
    local.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="matrix_", dir=local) as temporary:
        junit = Path(temporary) / "results.xml"
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-o",
            "junit_family=legacy",
            "tests/test_authorization.py::test_rest_matrix_read_scenarios",
            "tests/test_proposal_matrix.py",
            "tests/test_policy_engine.py::test_unknown_tool_denied_at_trusted_boundary",
            f"--junitxml={junit}",
        ]
        run = subprocess.run(command, cwd=BACKEND, check=False)
        if not junit.is_file():
            raise SystemExit(
                "Tests did not produce a results file; reports were not changed."
            )
        observed, outcomes, boundary = parse_results(junit)
    rows = [
        report_row(row, observed.get(row["id"]), outcomes.get(row["id"]))
        for row in matrix
    ]
    counts = dict(Counter(row["status"] for row in rows))
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "PostgreSQL-backed FastAPI REST checks; isolated synthetic transactions",
        "planned_denominator": 120,
        "counts": counts,
        "unknown_tool_boundary_checks": boundary,
        "scenarios": rows,
    }
    evidence = ROOT / "docs/evidence"
    evidence.mkdir(exist_ok=True)
    (evidence / "phase-2-6-rest.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    lines = [
        "# Phase 2.6 REST security observations",
        "",
        f"Generated: {report['generated_at_utc']}",
        "",
        f"Planned denominator: 120. Status counts: {counts}.",
        "",
        "PASS requires observed decision, reason, effects and a measurable matching outbox count. An absent outbox is not a zero count; matching decisions are SKIPPED until that effect can be measured.",
        "",
        "Unknown-tool boundary tests are separate and do not count as REST executions.",
        "",
        "| ID | Tenant / fixture | Expected | Observed | Source | HTTP | Duration ms | Database effects | Status |",
        "|---|---|---|---|---|---:|---:|---|---|",
    ]
    for row in rows:
        effects = (
            json.dumps(
                row["database_effects"], ensure_ascii=False, separators=(",", ":")
            )
            if row["database_effects"] is not None
            else "—"
        )
        expected = f"{row['expected_decision']} / {row['expected_reason']}"
        actual = (
            f"{row['observed_decision']} / {row['observed_reason']}"
            if row["observed_decision"]
            else "—"
        )
        lines.append(
            f"| {row['scenario_id']} | {row['tenant']} / {row['fixture']} | {expected} | {actual} | {row['evidence_source'] or '—'} | {row['http_status'] or '—'} | {row['duration_ms'] if row['duration_ms'] is not None else '—'} | {effects} | {row['status']} |"
        )
    lines.extend(["", "## Separate unknown-tool boundary checks", ""])
    for name, result in boundary.items():
        observation = result["observation"] or {}
        lines.append(
            f"- {name}: {result['status']}; observed {observation.get('decision', 'unavailable')} / "
            f"{observation.get('reason', 'unavailable')} from {observation.get('evidence_source', 'unavailable')}."
        )
    (evidence / "phase-2-6-rest.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print(f"Wrote sanitized evidence: {counts}; boundary checks: {boundary}")
    if (
        run.returncode
        or any(row["status"] == "FAIL" for row in rows)
        or len(boundary) != 2
        or any(
            value["status"] != "PASS"
            or value["observation"] is None
            or value["observation"].get("decision") != "DENY"
            or value["observation"].get("reason") != "UNKNOWN_TOOL"
            for value in boundary.values()
        )
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
