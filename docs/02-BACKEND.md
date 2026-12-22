# Backend contract

Use one modular FastAPI application. The specific contracts below refine the product brief. Prefix all APIs with /api/v1. Keep a single shared service layer.

## Suggested tree

- backend/app/{api,identity,policy,proposals,reviews,outbox,audit,providers} plus settings, database and main.
- backend/migrations, backend/tests, backend/pyproject.toml and a tested dependency lock.
- adapters/mcp for an official SDK stdio server that calls the service through a scoped local bridge. No DB credentials.
- frontend/src/app, components and lib with typed API helpers. One origin via a fixed Next.js rewrite to loopback FastAPI in development. No open proxy.
- tests/fixtures/intentlock_matrix.csv, tests/integration, docs/evidence, .github/workflows.
- Keep dev tools, migrations, fixtures and demo reset separate from public APIs.

## Storage invariants

Use UUID primary keys, UTC timestamptz and explicit foreign keys. Use composite references (tenant_id, id) across scoped tables with corresponding unique keys. Never trust a tenant value from a user or the model. Index tenant plus status/time for inbox and event queries.

| Table | Important fields and constraints |
|---|---|
| tenants, users | Unique slug, unique login, password hash, active flag. Separate local identities for reviewer and operator. |
| memberships, agents | Tenant, user or service principal, team, role, scopes, active flag and monotonic version. |
| sessions | Opaque session token digest, user, selected membership, expiry and revocation. Rotate on login. |
| contacts, cases | Tenant, verified destination and version. Case public reference, team, contact ID, state, public content, separate staff-only notes and version. |
| policies | One active revision per tenant. Track policy version and block when unavailable. |
| proposals | Actor, agent, tool, case, immutable reviewed content and destination, relevant version snapshot, status, server deadline, request key. Unique by tenant, actor, operation and request key. |
| reviews | One accepted reviewer decision per proposal, reviewer and membership revision, choice and time. Record forbidden attempts separately. |
| outbox | Unique tenant and proposal, receipt ID and created time. Simulated receipt only. Do not copy unrestricted payload into events. |
| audit_events | Correlation ID, redacted references, reason, status, policy version, latency and UTC time. App role insert/read only. |

## HTTP details

Use strict request schemas. Max draft 2,000 Unicode characters. Reject blank messages, unknown fields and control characters except line breaks. Preserve exactly the reviewed plain text. Require an opaque Idempotency-Key for writes with side effects. The caller's client request ID is this header. Scope by identity and operation. A retry with different content returns 409. Reads require current permission even for cached receipts.

| Method and path | Gate | Response |
|---|---|---|
| GET /health/live and /health/ready | Local health probes | Liveness reports process status. Readiness returns 503 on missing DB or required schema. No credentials or hostnames. |
| GET /system/mode | Local demo | Only safe provider mode and simulated delivery indicator. |
| POST /session, GET /session, DELETE /session | Rate-limited login, current account, logout | Opaque session cookie, safe identity and CSRF token. Validate Origin for login and CSRF on subsequent writes. |
| GET /cases and /cases/{id} | Operator scope | Public fields only, cursor list. 404 for inaccessible or absent case. |
| POST /drafts | Authorized operator, allowed case | Only case ID and task. Return suggested text and provider mode, no business effect. |
| POST /proposals | Authorized user and agent | case_id and draft only. Return 201, REVIEW, REVIEW_REQUIRED, proposal ID, PENDING and expiry. |
| GET /reviews and /reviews/{id} | Eligible reviewer | Pending items and a protected snapshot. No substitute recipient input. |
| POST /reviews/{id}/decision | Independent reviewer | decision and expected_version. Return status and decision time. |
| POST /dispatch/{id} | Dedicated internal dispatcher | No editable content. Return one simulated receipt, stale status, denial or error. Use a local CLI for demo dispatch. |
| GET /events and /outbox/{receipt_id} | Scoped auditor or authorized receipt reader | Redacted trace or receipt. Cursor pagination, bounded page size. |

Return 401 unauthenticated, 403 forbidden, 404 opaque out-of-scope, 409 conflict or stale, 410 expired, 422 invalid and 503 unavailable. Normalize validation errors so they never echo input values. The matrix uses internal decisions and reasons. Expose only safe reasons to the browser. Login failures must not enumerate users.

## Dispatch acceptance

Serialize updates under a consistent documented lock order, re-read policy and versions after acquiring locks, and recheck expiry using current database wall time after lock waits. Do not rely on a transaction start timestamp. Reauthorize at final write. Commit receipt, event and terminal transition together. An unavailable audit store must roll back the business write. A denied operation may produce a redacted audit event without altering another user's proposal. Explicitly test a racing contact change, double approval, stale role and rollback. Distinguish denied access to a receipt from re-execution.


## Phase 2.5 implementation notes

The REST draft and proposal endpoints use `app.policy` for typed, deny-by-default decisions. The server binds the tenant's `drafter` agent; clients cannot submit identities or recipients. A missing, invalid or inconsistent policy decision fails closed. The simulator returns a deterministic local template after its audit transaction and does not access private notes or call a provider.

Proposal creation locks the membership, agent, case, contact and active policy rows, rechecks current authorization and scope, and uses the existing tenant/actor/tool/request-key uniqueness constraint. A fingerprint of the exact case ID and draft detects changed retries. PostgreSQL commits the proposal, immutable snapshot and policy audit atomically; the database enforces the five-minute deadline. Current role and scope changes are checked on each request, but their revocations are not serialized with requests already in flight. Future dispatch must reauthorize and revalidate all bound versions. The Phase 2.5 implementation does not add review, dispatch or an outbox.


## Phase 3.1 review implementation

Revision `0007_proposal_reviews` adds immutable review records, tenant-aware reviewer and proposal references, one review per proposal, scoped request keys, server-controlled decision time and guarded proposal transitions. Its downgrade refuses to remove existing review history. Revision `0008_tenant_constraint_name` normalizes an older tenant uniqueness-constraint name without modifying tenant rows; `0009_review_expiry_guard` prevents a late stale transition after expiry. The review API uses current server-side reviewer role and permissions and rejects self-review by user ID. It locks reviewer membership, proposal, case, contact and policy, rechecks the session and grants, then checks PostgreSQL wall time and bound resource versions. Review, transition and redacted audit commit atomically. Review does not send or create an outbox record. See [review workflow](REVIEW-WORKFLOW.md).
