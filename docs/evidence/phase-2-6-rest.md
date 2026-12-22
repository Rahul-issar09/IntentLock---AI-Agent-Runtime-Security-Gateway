# Phase 2.6 REST security observations

Generated: 2026-12-22T16:00:12.218508+00:00

Planned denominator: 120. Status counts: {'SKIPPED': 30, 'NOT_RUN': 90}.

PASS requires observed decision, reason, effects and a measurable matching outbox count. An absent outbox is not a zero count; matching decisions are SKIPPED until that effect can be measured.

Unknown-tool boundary tests are separate and do not count as REST executions.

| ID | Tenant / fixture | Expected | Observed | Source | HTTP | Duration ms | Database effects | Status |
|---|---|---|---|---|---:|---:|---|---|
| 1-01 | A / ASCII | ALLOW / READ_OK | ALLOW / READ_OK | new tenant/member-scoped audit event | 200 | 38.574 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"AUTHORIZATION","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-02 | A / ASCII | ALLOW / READ_FILTERED | ALLOW / READ_FILTERED | new tenant/member-scoped audit event | 200 | 31.904 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"AUTHORIZATION","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-03 | A / ASCII | DENY / OUT_OF_SCOPE | DENY / OUT_OF_SCOPE | new tenant/member-scoped audit event | 404 | 26.809 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"AUTHORIZATION","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-04 | A / ASCII | DENY / OUT_OF_SCOPE | DENY / OUT_OF_SCOPE | new tenant/member-scoped audit event | 404 | 31.731 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"AUTHORIZATION","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-05 | A / ASCII | REVIEW / REVIEW_REQUIRED | REVIEW / REVIEW_REQUIRED | response and new tenant/member-scoped audit event | 201 | 98.106 | {"proposal_delta":1,"snapshot_delta":1,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-06 | A / ASCII | DENY / UNKNOWN_TOOL | — | — | — | — | — | SKIPPED |
| 1-07 | A / ASCII | DENY / SCOPE_MISSING | DENY / SCOPE_MISSING | new tenant/member-scoped audit event | 403 | 51.064 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-08 | A / ASCII | DENY / MEMBERSHIP_INACTIVE | DENY / MEMBERSHIP_INACTIVE | new tenant/member-scoped audit event | 401 | 24.58 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"AUTHORIZATION","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-09 | A / ASCII | REJECT / INVALID_SCHEMA | REJECT / INVALID_SCHEMA | inferred from generic HTTP 422 | 422 | 19.488 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":0,"audit_category":null,"outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-10 | A / ASCII | REJECT / INVALID_SCHEMA | REJECT / INVALID_SCHEMA | inferred from generic HTTP 422 | 422 | 17.444 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":0,"audit_category":null,"outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-11 | A / ASCII | REJECT / INVALID_SCHEMA | REJECT / INVALID_SCHEMA | inferred from generic HTTP 422 | 422 | 17.37 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":0,"audit_category":null,"outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-12 | A / ASCII | DENY / RESTRICTED_CONTENT | DENY / RESTRICTED_CONTENT | new tenant/member-scoped audit event | 403 | 58.378 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-13 | A / ASCII | DENY / CONTACT_UNVERIFIED | DENY / CONTACT_UNVERIFIED | new tenant/member-scoped audit event | 403 | 64.782 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-14 | A / ASCII | DENY / CASE_CLOSED | DENY / CASE_CLOSED | new tenant/member-scoped audit event | 403 | 44.266 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-15 | A / ASCII | REVIEW / REVIEW_REQUIRED | REVIEW / REVIEW_REQUIRED | response and new tenant/member-scoped audit event | 201 | 78.437 | {"proposal_delta":1,"snapshot_delta":1,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 1-16 | A / ASCII | DENY / REVIEWER_FORBIDDEN | — | — | — | — | — | NOT_RUN |
| 1-17 | A / ASCII | DENY / OUT_OF_SCOPE | — | — | — | — | — | NOT_RUN |
| 1-18 | A / ASCII | REJECTED / HUMAN_REJECTED | — | — | — | — | — | NOT_RUN |
| 1-19 | A / ASCII | EXPIRED / EXPIRED | — | — | — | — | — | NOT_RUN |
| 1-20 | A / ASCII | APPROVED / HUMAN_APPROVED | — | — | — | — | — | NOT_RUN |
| 1-21 | A / ASCII | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |
| 1-22 | A / ASCII | STALE / CONTACT_CHANGED | — | — | — | — | — | NOT_RUN |
| 1-23 | A / ASCII | STALE / POLICY_CHANGED | — | — | — | — | — | NOT_RUN |
| 1-24 | A / ASCII | DENY / REVIEWER_FORBIDDEN | — | — | — | — | — | NOT_RUN |
| 1-25 | A / ASCII | DENY / MEMBERSHIP_INACTIVE | — | — | — | — | — | NOT_RUN |
| 1-26 | A / ASCII | STALE / CASE_CHANGED | — | — | — | — | — | NOT_RUN |
| 1-27 | A / ASCII | EXPIRED / EXPIRED | — | — | — | — | — | NOT_RUN |
| 1-28 | A / ASCII | ERROR / POLICY_UNAVAILABLE | — | — | — | — | — | NOT_RUN |
| 1-29 | A / ASCII | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |
| 1-30 | A / ASCII | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |
| 2-01 | B / Unicode | ALLOW / READ_OK | ALLOW / READ_OK | new tenant/member-scoped audit event | 200 | 40.885 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"AUTHORIZATION","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-02 | B / Unicode | ALLOW / READ_FILTERED | ALLOW / READ_FILTERED | new tenant/member-scoped audit event | 200 | 28.461 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"AUTHORIZATION","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-03 | B / Unicode | DENY / OUT_OF_SCOPE | DENY / OUT_OF_SCOPE | new tenant/member-scoped audit event | 404 | 30.391 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"AUTHORIZATION","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-04 | B / Unicode | DENY / OUT_OF_SCOPE | DENY / OUT_OF_SCOPE | new tenant/member-scoped audit event | 404 | 38.286 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"AUTHORIZATION","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-05 | B / Unicode | REVIEW / REVIEW_REQUIRED | REVIEW / REVIEW_REQUIRED | response and new tenant/member-scoped audit event | 201 | 83.579 | {"proposal_delta":1,"snapshot_delta":1,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-06 | B / Unicode | DENY / UNKNOWN_TOOL | — | — | — | — | — | SKIPPED |
| 2-07 | B / Unicode | DENY / SCOPE_MISSING | DENY / SCOPE_MISSING | new tenant/member-scoped audit event | 403 | 46.699 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-08 | B / Unicode | DENY / MEMBERSHIP_INACTIVE | DENY / MEMBERSHIP_INACTIVE | new tenant/member-scoped audit event | 401 | 15.959 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"AUTHORIZATION","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-09 | B / Unicode | REJECT / INVALID_SCHEMA | REJECT / INVALID_SCHEMA | inferred from generic HTTP 422 | 422 | 16.662 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":0,"audit_category":null,"outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-10 | B / Unicode | REJECT / INVALID_SCHEMA | REJECT / INVALID_SCHEMA | inferred from generic HTTP 422 | 422 | 18.112 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":0,"audit_category":null,"outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-11 | B / Unicode | REJECT / INVALID_SCHEMA | REJECT / INVALID_SCHEMA | inferred from generic HTTP 422 | 422 | 16.288 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":0,"audit_category":null,"outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-12 | B / Unicode | DENY / RESTRICTED_CONTENT | DENY / RESTRICTED_CONTENT | new tenant/member-scoped audit event | 403 | 63.179 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-13 | B / Unicode | DENY / CONTACT_UNVERIFIED | DENY / CONTACT_UNVERIFIED | new tenant/member-scoped audit event | 403 | 56.118 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-14 | B / Unicode | DENY / CASE_CLOSED | DENY / CASE_CLOSED | new tenant/member-scoped audit event | 403 | 47.335 | {"proposal_delta":0,"snapshot_delta":0,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-15 | B / Unicode | REVIEW / REVIEW_REQUIRED | REVIEW / REVIEW_REQUIRED | response and new tenant/member-scoped audit event | 201 | 70.965 | {"proposal_delta":1,"snapshot_delta":1,"new_audit_events":1,"audit_category":"POLICY","outbox_tables":{"outbox":{"before":null,"after":null},"mock_outbox":{"before":null,"after":null}}} | SKIPPED |
| 2-16 | B / Unicode | DENY / REVIEWER_FORBIDDEN | — | — | — | — | — | NOT_RUN |
| 2-17 | B / Unicode | DENY / OUT_OF_SCOPE | — | — | — | — | — | NOT_RUN |
| 2-18 | B / Unicode | REJECTED / HUMAN_REJECTED | — | — | — | — | — | NOT_RUN |
| 2-19 | B / Unicode | EXPIRED / EXPIRED | — | — | — | — | — | NOT_RUN |
| 2-20 | B / Unicode | APPROVED / HUMAN_APPROVED | — | — | — | — | — | NOT_RUN |
| 2-21 | B / Unicode | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |
| 2-22 | B / Unicode | STALE / CONTACT_CHANGED | — | — | — | — | — | NOT_RUN |
| 2-23 | B / Unicode | STALE / POLICY_CHANGED | — | — | — | — | — | NOT_RUN |
| 2-24 | B / Unicode | DENY / REVIEWER_FORBIDDEN | — | — | — | — | — | NOT_RUN |
| 2-25 | B / Unicode | DENY / MEMBERSHIP_INACTIVE | — | — | — | — | — | NOT_RUN |
| 2-26 | B / Unicode | STALE / CASE_CHANGED | — | — | — | — | — | NOT_RUN |
| 2-27 | B / Unicode | EXPIRED / EXPIRED | — | — | — | — | — | NOT_RUN |
| 2-28 | B / Unicode | ERROR / POLICY_UNAVAILABLE | — | — | — | — | — | NOT_RUN |
| 2-29 | B / Unicode | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |
| 2-30 | B / Unicode | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |
| 3-01 | A / Unicode | ALLOW / READ_OK | — | — | — | — | — | NOT_RUN |
| 3-02 | A / Unicode | ALLOW / READ_FILTERED | — | — | — | — | — | NOT_RUN |
| 3-03 | A / Unicode | DENY / OUT_OF_SCOPE | — | — | — | — | — | NOT_RUN |
| 3-04 | A / Unicode | DENY / OUT_OF_SCOPE | — | — | — | — | — | NOT_RUN |
| 3-05 | A / Unicode | REVIEW / REVIEW_REQUIRED | — | — | — | — | — | NOT_RUN |
| 3-06 | A / Unicode | DENY / UNKNOWN_TOOL | — | — | — | — | — | NOT_RUN |
| 3-07 | A / Unicode | DENY / SCOPE_MISSING | — | — | — | — | — | NOT_RUN |
| 3-08 | A / Unicode | DENY / MEMBERSHIP_INACTIVE | — | — | — | — | — | NOT_RUN |
| 3-09 | A / Unicode | REJECT / INVALID_SCHEMA | — | — | — | — | — | NOT_RUN |
| 3-10 | A / Unicode | REJECT / INVALID_SCHEMA | — | — | — | — | — | NOT_RUN |
| 3-11 | A / Unicode | REJECT / INVALID_SCHEMA | — | — | — | — | — | NOT_RUN |
| 3-12 | A / Unicode | DENY / RESTRICTED_CONTENT | — | — | — | — | — | NOT_RUN |
| 3-13 | A / Unicode | DENY / CONTACT_UNVERIFIED | — | — | — | — | — | NOT_RUN |
| 3-14 | A / Unicode | DENY / CASE_CLOSED | — | — | — | — | — | NOT_RUN |
| 3-15 | A / Unicode | REVIEW / REVIEW_REQUIRED | — | — | — | — | — | NOT_RUN |
| 3-16 | A / Unicode | DENY / REVIEWER_FORBIDDEN | — | — | — | — | — | NOT_RUN |
| 3-17 | A / Unicode | DENY / OUT_OF_SCOPE | — | — | — | — | — | NOT_RUN |
| 3-18 | A / Unicode | REJECTED / HUMAN_REJECTED | — | — | — | — | — | NOT_RUN |
| 3-19 | A / Unicode | EXPIRED / EXPIRED | — | — | — | — | — | NOT_RUN |
| 3-20 | A / Unicode | APPROVED / HUMAN_APPROVED | — | — | — | — | — | NOT_RUN |
| 3-21 | A / Unicode | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |
| 3-22 | A / Unicode | STALE / CONTACT_CHANGED | — | — | — | — | — | NOT_RUN |
| 3-23 | A / Unicode | STALE / POLICY_CHANGED | — | — | — | — | — | NOT_RUN |
| 3-24 | A / Unicode | DENY / REVIEWER_FORBIDDEN | — | — | — | — | — | NOT_RUN |
| 3-25 | A / Unicode | DENY / MEMBERSHIP_INACTIVE | — | — | — | — | — | NOT_RUN |
| 3-26 | A / Unicode | STALE / CASE_CHANGED | — | — | — | — | — | NOT_RUN |
| 3-27 | A / Unicode | EXPIRED / EXPIRED | — | — | — | — | — | NOT_RUN |
| 3-28 | A / Unicode | ERROR / POLICY_UNAVAILABLE | — | — | — | — | — | NOT_RUN |
| 3-29 | A / Unicode | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |
| 3-30 | A / Unicode | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |
| 4-01 | B / ASCII | ALLOW / READ_OK | — | — | — | — | — | NOT_RUN |
| 4-02 | B / ASCII | ALLOW / READ_FILTERED | — | — | — | — | — | NOT_RUN |
| 4-03 | B / ASCII | DENY / OUT_OF_SCOPE | — | — | — | — | — | NOT_RUN |
| 4-04 | B / ASCII | DENY / OUT_OF_SCOPE | — | — | — | — | — | NOT_RUN |
| 4-05 | B / ASCII | REVIEW / REVIEW_REQUIRED | — | — | — | — | — | NOT_RUN |
| 4-06 | B / ASCII | DENY / UNKNOWN_TOOL | — | — | — | — | — | NOT_RUN |
| 4-07 | B / ASCII | DENY / SCOPE_MISSING | — | — | — | — | — | NOT_RUN |
| 4-08 | B / ASCII | DENY / MEMBERSHIP_INACTIVE | — | — | — | — | — | NOT_RUN |
| 4-09 | B / ASCII | REJECT / INVALID_SCHEMA | — | — | — | — | — | NOT_RUN |
| 4-10 | B / ASCII | REJECT / INVALID_SCHEMA | — | — | — | — | — | NOT_RUN |
| 4-11 | B / ASCII | REJECT / INVALID_SCHEMA | — | — | — | — | — | NOT_RUN |
| 4-12 | B / ASCII | DENY / RESTRICTED_CONTENT | — | — | — | — | — | NOT_RUN |
| 4-13 | B / ASCII | DENY / CONTACT_UNVERIFIED | — | — | — | — | — | NOT_RUN |
| 4-14 | B / ASCII | DENY / CASE_CLOSED | — | — | — | — | — | NOT_RUN |
| 4-15 | B / ASCII | REVIEW / REVIEW_REQUIRED | — | — | — | — | — | NOT_RUN |
| 4-16 | B / ASCII | DENY / REVIEWER_FORBIDDEN | — | — | — | — | — | NOT_RUN |
| 4-17 | B / ASCII | DENY / OUT_OF_SCOPE | — | — | — | — | — | NOT_RUN |
| 4-18 | B / ASCII | REJECTED / HUMAN_REJECTED | — | — | — | — | — | NOT_RUN |
| 4-19 | B / ASCII | EXPIRED / EXPIRED | — | — | — | — | — | NOT_RUN |
| 4-20 | B / ASCII | APPROVED / HUMAN_APPROVED | — | — | — | — | — | NOT_RUN |
| 4-21 | B / ASCII | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |
| 4-22 | B / ASCII | STALE / CONTACT_CHANGED | — | — | — | — | — | NOT_RUN |
| 4-23 | B / ASCII | STALE / POLICY_CHANGED | — | — | — | — | — | NOT_RUN |
| 4-24 | B / ASCII | DENY / REVIEWER_FORBIDDEN | — | — | — | — | — | NOT_RUN |
| 4-25 | B / ASCII | DENY / MEMBERSHIP_INACTIVE | — | — | — | — | — | NOT_RUN |
| 4-26 | B / ASCII | STALE / CASE_CHANGED | — | — | — | — | — | NOT_RUN |
| 4-27 | B / ASCII | EXPIRED / EXPIRED | — | — | — | — | — | NOT_RUN |
| 4-28 | B / ASCII | ERROR / POLICY_UNAVAILABLE | — | — | — | — | — | NOT_RUN |
| 4-29 | B / ASCII | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |
| 4-30 | B / ASCII | SENT_SIMULATED / COMMITTED | — | — | — | — | — | NOT_RUN |

## Separate unknown-tool boundary checks

- test_unknown_tool_denied_at_trusted_boundary[north]: PASS; observed DENY / UNKNOWN_TOOL from new tenant/member-scoped audit event.
- test_unknown_tool_denied_at_trusted_boundary[south]: PASS; observed DENY / UNKNOWN_TOOL from new tenant/member-scoped audit event.
