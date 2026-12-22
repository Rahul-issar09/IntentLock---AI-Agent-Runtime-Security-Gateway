# Phase 3.1 review REST observations

Generated: 2026-12-22T18:41:11.970227+00:00

The denominator remains 120 planned scenarios. This run covers ten review cases. An absent outbox is not counted as zero.

| ID | Fixture | Expected | Observed | HTTP | Audit/effects | Status |
|---|---|---|---|---:|---|---|
| 1-16 | ASCII | DENY / REVIEWER_FORBIDDEN | DENY / REVIEWER_FORBIDDEN | 403 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"APPROVAL","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}},"review_delta":0,"proposal_status":"PENDING"} | SKIPPED |
| 1-17 | ASCII | DENY / OUT_OF_SCOPE | DENY / OUT_OF_SCOPE | 404 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"APPROVAL","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}},"review_delta":0,"proposal_status":"PENDING"} | SKIPPED |
| 1-18 | ASCII | REJECTED / HUMAN_REJECTED | REJECTED / HUMAN_REJECTED | 200 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"APPROVAL","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}},"review_delta":1,"proposal_status":"REJECTED"} | SKIPPED |
| 1-19 | ASCII | EXPIRED / EXPIRED | EXPIRED / EXPIRED | 410 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"APPROVAL","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}},"review_delta":0,"proposal_status":"EXPIRED"} | SKIPPED |
| 1-20 | ASCII | APPROVED / HUMAN_APPROVED | APPROVED / HUMAN_APPROVED | 200 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"APPROVAL","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}},"review_delta":1,"proposal_status":"APPROVED"} | SKIPPED |
| 2-16 | Unicode | DENY / REVIEWER_FORBIDDEN | DENY / REVIEWER_FORBIDDEN | 403 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"APPROVAL","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}},"review_delta":0,"proposal_status":"PENDING"} | SKIPPED |
| 2-17 | Unicode | DENY / OUT_OF_SCOPE | DENY / OUT_OF_SCOPE | 404 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"APPROVAL","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}},"review_delta":0,"proposal_status":"PENDING"} | SKIPPED |
| 2-18 | Unicode | REJECTED / HUMAN_REJECTED | REJECTED / HUMAN_REJECTED | 200 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"APPROVAL","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}},"review_delta":1,"proposal_status":"REJECTED"} | SKIPPED |
| 2-19 | Unicode | EXPIRED / EXPIRED | EXPIRED / EXPIRED | 410 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"APPROVAL","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}},"review_delta":0,"proposal_status":"EXPIRED"} | SKIPPED |
| 2-20 | Unicode | APPROVED / HUMAN_APPROVED | APPROVED / HUMAN_APPROVED | 200 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"APPROVAL","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}},"review_delta":1,"proposal_status":"APPROVED"} | SKIPPED |
