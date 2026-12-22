"""Run and record internal revalidation observations, not REST dispatch results."""

import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from app.settings import load_settings


def main():
    load_settings()
    target = urlsplit(os.environ.get("INTENTLOCK_TEST_DATABASE_URL", ""))
    if (target.hostname, target.port, target.path) != (
        "127.0.0.1",
        5433,
        "/intentlock_test",
    ):
        raise SystemExit("Requires local intentlock_test on port 5433")
    with tempfile.TemporaryDirectory() as temp:
        report = Path(temp) / "results.xml"
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--tb=short",
            "tests/test_execution_matrix.py",
            f"--junitxml={report}",
            "-o",
            "junit_family=legacy",
        ]
        if subprocess.call(command) != 0:
            raise SystemExit("Matrix test failed; evidence was not replaced")
        results = []
        for case in ET.parse(report).iter("testcase"):
            match = re.search(
                r"\[(\d+)-[^\]]+-(ascii|unicode)\]$", case.get("name", "")
            )
            prop = case.find("./properties/property[@name='observation']")
            if (
                not match
                or prop is None
                or case.find("failure") is not None
                or case.find("skipped") is not None
            ):
                raise SystemExit(
                    "Incomplete matrix observation; evidence was not replaced"
                )
            number, fixture = match.groups()
            results.append(
                {
                    "id": f"{'1' if fixture == 'ascii' else '2'}-{int(number):02}",
                    "fixture": fixture.upper(),
                    "observation": json.loads(prop.get("value")),
                }
            )
        if len(results) != 14 or len({r["id"] for r in results}) != 14:
            raise SystemExit(
                "Expected 14 unique observations; evidence was not replaced"
            )
        results.sort(key=lambda row: row["id"])
        evidence = {
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "scope": "Internal transaction revalidation only; REST dispatch and outbox not implemented",
            "database": "local PostgreSQL intentlock_test",
            "observations": results,
            "rest_execution_status": "NOT_RUN",
            "mock_outbox_count": None,
        }
        destination = Path(__file__).resolve().parents[2] / "docs" / "evidence"
        destination.mkdir(exist_ok=True)
        (destination / "phase-3-2-revalidation.json").write_text(
            json.dumps(evidence, indent=2) + "\n", encoding="utf-8"
        )
        lines = [
            "# Phase 3.2 internal revalidation evidence",
            "",
            f"Recorded: {evidence['recorded_at_utc']}",
            "",
            "These observations exercise the internal service against PostgreSQL. They do not execute REST dispatch or measure sends. The REST execution matrix remains NOT_RUN.",
            "",
            "| Scenario | Fixture | Service decision | Reason | Audit decision | Proposal state |",
            "|---|---|---|---|---|---|",
        ]
        for row in results:
            item = row["observation"]
            lines.append(
                f"| {row['id']} | {row['fixture']} | {item['decision']} | {item['reason']} | {item['audit_decision']} | {item['proposal_status']} |"
            )
        lines.extend(
            [
                "",
                "Audit reason codes matched the service reasons. Audit records use DENY for blocked stale and expired states. Mock outbox count is unavailable, not zero.",
                "",
            ]
        )
        (destination / "phase-3-2-revalidation.md").write_text(
            "\n".join(lines), encoding="utf-8"
        )
        print("Recorded 14 internal observations; REST dispatch remains NOT_RUN.")


if __name__ == "__main__":
    main()
