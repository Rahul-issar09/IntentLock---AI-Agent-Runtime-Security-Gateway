# Phase 3.2 internal revalidation evidence

Recorded: 2026-12-22T19:19:21.730149+00:00

These observations exercise the internal service against PostgreSQL. They do not execute REST dispatch or measure sends. The REST execution matrix remains NOT_RUN.

| Scenario | Fixture | Service decision | Reason | Audit decision | Proposal state |
|---|---|---|---|---|---|
| 1-22 | ASCII | STALE | CONTACT_CHANGED | DENY | STALE |
| 1-23 | ASCII | STALE | POLICY_CHANGED | DENY | STALE |
| 1-24 | ASCII | DENY | REVIEWER_FORBIDDEN | DENY | DENIED |
| 1-25 | ASCII | DENY | MEMBERSHIP_INACTIVE | DENY | DENIED |
| 1-26 | ASCII | STALE | CASE_CHANGED | DENY | STALE |
| 1-27 | ASCII | EXPIRED | EXPIRED | DENY | EXPIRED |
| 1-28 | ASCII | ERROR | POLICY_UNAVAILABLE | ERROR | APPROVED |
| 2-22 | UNICODE | STALE | CONTACT_CHANGED | DENY | STALE |
| 2-23 | UNICODE | STALE | POLICY_CHANGED | DENY | STALE |
| 2-24 | UNICODE | DENY | REVIEWER_FORBIDDEN | DENY | DENIED |
| 2-25 | UNICODE | DENY | MEMBERSHIP_INACTIVE | DENY | DENIED |
| 2-26 | UNICODE | STALE | CASE_CHANGED | DENY | STALE |
| 2-27 | UNICODE | EXPIRED | EXPIRED | DENY | EXPIRED |
| 2-28 | UNICODE | ERROR | POLICY_UNAVAILABLE | ERROR | APPROVED |

Audit reason codes matched the service reasons. Audit records use DENY for blocked stale and expired states. Mock outbox count is unavailable, not zero.
