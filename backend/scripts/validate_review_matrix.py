"""Run review REST matrix tests and write redacted observed results."""

import csv
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from app.settings import load_settings

ROOT = Path(__file__).resolve().parents[2]
SELECTED = {f"{tenant}-{number}" for tenant in (1, 2) for number in range(16, 21)}


def main():
    load_settings()
    url = os.environ.get("INTENTLOCK_TEST_DATABASE_URL", "")
    parts = urlsplit(url)
    if (
        not url.startswith("postgresql+psycopg://")
        or (parts.hostname, parts.port, parts.path)
        != ("127.0.0.1", 5433, "/intentlock_test")
        or url == os.environ.get("DATABASE_URL")
    ):
        raise SystemExit(
            "Requires a distinct local intentlock_test database on port 5433."
        )
    with (ROOT / "tests/fixtures/intentlock_matrix.csv").open(
        encoding="utf-8", newline=""
    ) as source:
        all_rows = list(csv.DictReader(source))
    if len(all_rows) != 120 or len({row["id"] for row in all_rows}) != 120:
        raise SystemExit("Expected exactly 120 unique matrix scenarios.")
    local = ROOT / ".local"
    local.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="review_matrix_", dir=local) as temp:
        xml = Path(temp) / "results.xml"
        run = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-o",
                "junit_family=legacy",
                "tests/test_review_matrix.py",
                f"--junitxml={xml}",
            ],
            cwd=ROOT / "backend",
            check=False,
        )
        if not xml.is_file():
            raise SystemExit("No test result file; reports were not changed.")
        observations = {}
        for case in ET.parse(xml).iter("testcase"):
            properties = case.find("properties")
            if properties is None:
                continue
            for item in properties:
                if item.attrib.get("name") == "review_matrix_observation":
                    row = json.loads(item.attrib["value"])
                    identifier = row["scenario_id"]
                    if identifier in observations:
                        raise SystemExit("Duplicate review scenario evidence.")
                    row["test_outcome"] = (
                        "FAIL"
                        if case.find("failure") is not None
                        or case.find("error") is not None
                        or case.find("skipped") is not None
                        else "PASS"
                    )
                    observations[identifier] = row
    rows = []
    for expected in (row for row in all_rows if row["id"] in SELECTED):
        result = {
            "scenario_id": expected["id"],
            "tenant": expected["tenant"],
            "fixture": expected["fixture"],
            "expected_decision": expected["expected_result"],
            "expected_reason": expected["expected_reason"],
            "expected_mock_sends": int(expected["final_mock_sends"]),
            "status": "FAIL",
        }
        actual = observations.get(expected["id"])
        if actual is None:
            result["explanation"] = "Missing request observation."
        else:
            result.update(actual)
            effects = actual.get("database_effects", {})
            expected_reviews = 1 if expected["id"].endswith(("18", "20")) else 0
            suffix = expected["id"][-2:]
            expected_audit = {
                "16": "DENY",
                "17": "DENY",
                "18": "REJECT",
                "19": "DENY",
                "20": "ALLOW",
            }[suffix]
            expected_http = {"16": 403, "17": 404, "18": 200, "19": 410, "20": 200}[
                suffix
            ]
            expected_status = {
                "16": "PENDING",
                "17": "PENDING",
                "18": "REJECTED",
                "19": "EXPIRED",
                "20": "APPROVED",
            }[suffix]
            matches = (
                actual.get("observed_decision") == result["expected_decision"]
                and actual.get("observed_reason") == result["expected_reason"]
                and actual.get("audit_decision") == expected_audit
                and actual.get("http_status") == expected_http
                and actual.get("evidence_source")
                == "response, new actor-scoped audit event and proposal state"
                and isinstance(actual.get("duration_ms"), (int, float))
                and actual["duration_ms"] >= 0
                and effects.get("proposal_status") == expected_status
                and effects.get("review_delta") == expected_reviews
                and effects.get("new_audit_events") == 1
                and actual.get("test_outcome") == "PASS"
                and (
                    not expected["id"].endswith("19")
                    or actual.get("exact_expiry_clock")
                    == "test-only database clock equals deadline"
                )
            )
            measured = [
                value
                for value in effects.get("outbox_tables", {}).values()
                if value.get("before") is not None and value.get("after") is not None
            ]
            if not matches:
                result["explanation"] = (
                    "Test or observed security decision/effects did not match."
                )
            elif not measured:
                result.update(
                    status="SKIPPED",
                    explanation="Decision and reason matched; mock outbox count unavailable because no outbox table exists.",
                )
            elif any(
                value["after"] - value["before"] != result["expected_mock_sends"]
                for value in measured
            ):
                result["explanation"] = "Observed outbox count changed unexpectedly."
            else:
                result["status"] = "PASS"
        rows.append(result)
    if len(rows) != 10:
        raise SystemExit("Unexpected matrix selection.")
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "planned_denominator": 120,
        "scope": "Ten review REST scenarios; isolated PostgreSQL synthetic fixtures",
        "other_matrix_scenarios": "Not evaluated by this review-only run",
        "observations": rows,
    }
    output = ROOT / "docs/evidence"
    (output / "phase-3-1-rest.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    lines = [
        "# Phase 3.1 review REST observations",
        "",
        f"Generated: {report['generated_at_utc']}",
        "",
        "The denominator remains 120 planned scenarios. This run covers ten review cases. An absent outbox is not counted as zero.",
        "",
        "| ID | Fixture | Expected | Observed | HTTP | Audit/effects | Status |",
        "|---|---|---|---|---:|---|---|",
    ]
    for row in rows:
        effects = json.dumps(
            row.get("database_effects"), ensure_ascii=False, separators=(",", ":")
        )
        lines.append(
            f"| {row['scenario_id']} | {row['fixture']} | {row['expected_decision']} / {row['expected_reason']} | {row.get('observed_decision', '—')} / {row.get('observed_reason', '—')} | {row.get('http_status', '—')} | {effects} | {row['status']} |"
        )
    (output / "phase-3-1-rest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        "Review matrix statuses:",
        {
            status: sum(row["status"] == status for row in rows)
            for status in ("PASS", "FAIL", "SKIPPED")
        },
    )
    if run.returncode or any(row["status"] == "FAIL" for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
