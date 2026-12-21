# IntentLock — AI Agent Runtime Security Gateway

What happens when a customer's email changes after a reviewer approves an AI-generated reply? IntentLock is designed to stop the send, show what changed and require a fresh review.

**Status** · Phase 1 foundation is in progress. Health endpoints, a tenant migration and an initial shell have been checked against local PostgreSQL. Review, dispatch and a working mock outbox are future milestones. All examples use synthetic data.

## Planned demonstration

1. A scoped assistant proposes a reply. The server resolves the recipient.
2. A second user reviews the exact draft and destination.
3. A change to the contact, case or policy invalidates the approval before dispatch.
4. A new, valid approval produces one simulated receipt, even if the request is retried.

## Build guide

- [Product, threat model and research](docs/01-PRODUCT.md)
- [API and PostgreSQL contracts](docs/02-BACKEND.md)
- [Simulation, cloud providers and MCP](docs/03-AI.md)
- [Reviewer interface and demo](docs/04-UI.md)
- [Implementation milestones and release checks](docs/05-DELIVERY.md)

The [test matrix](tests/fixtures/intentlock_matrix.csv) specifies 30 scenarios across two tenants and two interfaces. All 120 planned cases are unrun. The default simulation is designed to require no cloud credentials or local model.


## Local development on Windows

Prerequisites: Python 3.14, Node.js 24, npm and a local PostgreSQL service. Install these independently; no Docker, model, GPU, provider key or paid service is required. Use a PostgreSQL role with permission to create tables in two **separately created** empty databases, `intentlock_dev` and `intentlock_test`. Do not use an existing database with valuable data. The test migration only accepts a distinct database whose name ends in `_test`; it applies a migration and does not reset it.

From PowerShell at the repository root, configure your own local PostgreSQL URLs in your session. Replace placeholders with credentials you created locally; never commit them. The API and Alembic load `backend/.env` automatically; process environment variables take precedence.

```powershell
python -m venv backend/.venv
backend/.venv/Scripts/python -m pip install -r backend/requirements.txt
$env:DATABASE_URL = 'postgresql+psycopg://intentlock:YOUR_LOCAL_PASSWORD@127.0.0.1:5433/intentlock_dev'
$env:INTENTLOCK_TEST_DATABASE_URL = 'postgresql+psycopg://intentlock:YOUR_LOCAL_PASSWORD@127.0.0.1:5433/intentlock_test'
Set-Location backend
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

In another PowerShell terminal from the repository root:

```powershell
Set-Location frontend
npm ci --ignore-scripts
npm run dev
```

Open http://127.0.0.1:3000. The API listens at http://127.0.0.1:8000; probes are `/api/v1/health/live`, `/api/v1/health/ready` and `/api/v1/system/mode`. The UI forwards only `/api/v1` to the fixed local API. Stop each server with Ctrl+C. Stop only the PostgreSQL service you started for this project using your normal service controls. For Unix-like systems, use `python3 -m venv backend/.venv` and replace `.venv/Scripts/python` with `.venv/bin/python`; export the same environment variables.

Run checks sequentially on an 8 GB machine, with the frontend dev server stopped before the build:

```powershell
Set-Location backend
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m pytest -q
Set-Location ../frontend
npm run lint
npm run typecheck
npm run build
```

The migration test is skipped if `INTENTLOCK_TEST_DATABASE_URL` is absent. Confirm it ran against the designated disposable PostgreSQL database before claiming migration verification. No SQLite substitute is used. A clean dependency installation remains pending. CI has not been observed. There is no real delivery, provider integration, authorized case handling, policy enforcement or outbox yet; the mode endpoint describes the intended safe operating mode, not a completed workflow. The 120 matrix scenarios remain unrun.

The npm lockfile records the frontend dependency tree. `backend/requirements-windows.lock` records the locally installed Python 3.14 environment; a clean installation and cross-platform lock have not yet been validated. The API and Alembic load `backend/.env` without overriding process environment variables. Keep the port in your private `.env` consistent with your PostgreSQL service. The loader and process-variable precedence have been tested; a clean installation remains unverified.


## Identity storage

Migration `0002_identity_schema` adds users, memberships, tenant-scoped roles and role assignments, permissions, sessions, agents and agent scopes. Composite foreign keys prevent cross-tenant role and agent assignments and bind each session to its actual user membership. The migration extends the existing tenant table without resetting data. Apply it using `python -m alembic upgrade head` from `backend` after selecting the intended database.

Authentication and server-side sessions are implemented. Permission enforcement, fixture seeding and protected case routes are not implemented yet. `password_hash` stores a hash supplied by the future authentication service; the database does not hash passwords. The test suite migrates the designated test database and uses transaction rollback for its synthetic data. Never point `INTENTLOCK_TEST_DATABASE_URL` at development data.


## Enterprise resources

Migration `0003_enterprise_resources` adds tenant-scoped contacts, support cases and separate internal notes. Composite foreign keys prevent references to contacts, cases and memberships in another tenant. `PublicCase` explicitly projects public fields; `RestrictedNote` is a separate schema and does not itself authorize access. No resource API or authorization is provided yet.

Contacts and cases use SQLAlchemy optimistic version checking on ORM flush. PostgreSQL triggers require every UPDATE to advance the version by exactly one, including raw SQL and bulk updates; they also set `updated_at`. For raw SQL or bulk updates, callers must include both an expected-version predicate and `version = version + 1`, and verify the affected row count. The trigger rejects a missing increment but cannot prevent lost updates by blind SQL that increments without a predicate. Database owners can bypass triggers; direct database access remains trusted. Internal notes are separate and have no automatic version control.


## Security persistence foundation

Migration `0004_security_foundation` adds tenant-scoped `security_policies`, `action_proposals`, `proposal_snapshots` and `audit_events`. A policy revision has immutable content and an author; only its active flag may change. Revisions increase per tenant and a partial unique index permits at most one active revision. Future policy services must validate input against `PolicyConfig` and revalidate the active revision before any action.

A proposal starts as `PENDING`; PostgreSQL sets its five-minute deadline. The database allows lifecycle labels for future services, but does not implement or authorize transitions. A tenant, actor, operation and request key have a unique constraint. The future service must compute a canonical request fingerprint, compare it on retries and reject changed payloads. This storage constraint alone is not replay protection for execution.

Each committed proposal requires one immutable snapshot, bound to its tenant and checked against the current stored contact, case, agent, membership and policy when inserted. Snapshot and audit UPDATE, DELETE and TRUNCATE are blocked by PostgreSQL triggers. Triggers also protect policy history. These controls constrain ordinary application SQL, including when the current demo database user owns the tables; a database administrator or table owner who can disable triggers remains trusted. A separate runtime role with only the required audit INSERT and SELECT privileges is still needed and has not been provisioned or validated; migrations must use a distinct privileged role. Do not grant the runtime role table ownership, UPDATE, DELETE, TRUNCATE or trigger-management privileges.

Audit metadata is limited to known channel and operation values, reason codes are enumerated, and user content is not accepted as metadata. The database cannot prevent a privileged writer from misusing other fields outside this contract; the future application must validate through `AuditMetadata` and never log prompts, addresses, credentials, notes or drafts. Indexes cover proposal status and expiry, tenant audit time, correlation ID, tenant actor/agent time, policy revisions and scoped idempotency. No real delivery, approval endpoint or policy engine exists yet.

```mermaid
erDiagram
    TENANTS ||--o{ SECURITY_POLICIES : owns
    MEMBERSHIPS ||--o{ SECURITY_POLICIES : authors
    TENANTS ||--o{ ACTION_PROPOSALS : owns
    MEMBERSHIPS ||--o{ ACTION_PROPOSALS : requests
    AGENTS ||--o{ ACTION_PROPOSALS : proposes
    SUPPORT_CASES ||--o{ ACTION_PROPOSALS : references
    CONTACTS ||--o{ ACTION_PROPOSALS : destination
    SECURITY_POLICIES ||--o{ ACTION_PROPOSALS : governs
    ACTION_PROPOSALS ||--|| PROPOSAL_SNAPSHOTS : has
    TENANTS ||--o{ AUDIT_EVENTS : records
    ACTION_PROPOSALS o|--o{ AUDIT_EVENTS : referenced_by
```


## Local authentication

The backend uses Argon2id (default 19 MiB, two iterations, one lane) and stores only password hashes and digests of random session tokens. Install the updated backend requirements and migrate the intended database before using sessions. Set a private, random `SESSION_SECRET` of at least 32 characters in `backend/.env`; do not use the example placeholder. The session lasts eight hours, is bound to one user and membership, and is rechecked against current user and membership status. Signing in rotates any current session.

Use `AUTH_TRUSTED_ORIGIN` for the exact frontend origin, for example `http://127.0.0.1:3000` locally. HTTP origins are restricted to localhost in development; non-development origins require HTTPS and `AUTH_COOKIE_SECURE=true`. The cookie is HttpOnly, SameSite=Strict and host-only. Login requires the configured Origin; logout requires both that Origin and the `X-CSRF-Token` returned by login or current-session. Tokens must not be put in browser storage. The existing Next rewrite forwards `/api/v1` to loopback.

`POST /api/v1/session` accepts `login`, `password` and the tenant slug as `tenant`; it returns user, membership and tenant IDs, the tenant slug and CSRF token. `GET /api/v1/session` returns the same safe session context. `DELETE /api/v1/session` revokes it. Login failures return a generic 401, invalid Origin or CSRF returns 403, invalid request schemas return a generic 422, throttling returns 429 with `Retry-After`, and an unavailable database or secret returns 503. No registration route exists.

Login throttling uses bounded, process-local account and source buckets (`AUTH_RATE_LIMIT`, `AUTH_RATE_WINDOW_SECONDS`, `AUTH_RATE_MAX_ENTRIES`). It resets on restart and does not coordinate across workers. The Next rewrite makes the backend see the proxy as the source; do not trust forwarded headers without a separately configured trusted-proxy boundary. Unauthenticated failures and rate limits produce generic process log events without identity or request body, because the tenant cannot be authenticated. Successful logins, session creation, authenticated invalidation and logout write tenant-scoped audit events in the same database transaction; failed unauthenticated attempts cannot be safely assigned to a tenant audit record. Event duration is currently a zero placeholder.

To create a synthetic development account, first provision an existing fictional tenant and verify `DATABASE_URL` points to the intended development database. From `backend`, run `.venv/Scripts/python -m scripts.create_synthetic_user`; the prompt accepts only an `@example.invalid` login and reads the password without echoing it. It does not create roles or grant authorization. Do not commit `.env` or any credentials.

### Database runtime permissions

Use a migration owner distinct from a non-owner runtime login. After an administrator creates those roles using their normal local procedure, grant the runtime role schema USAGE, SELECT on `tenants`, `users`, `memberships`, `sessions` and `audit_events`, INSERT on `sessions`, UPDATE of `sessions.revoked_at` and `users.password_hash`, and INSERT on `audit_events`. Do not grant audit UPDATE, DELETE or TRUNCATE, table ownership, schema CREATE or membership in an owner role. For example, an administrator can substitute the exact pre-created runtime role identifier into these commands:

```sql
GRANT USAGE ON SCHEMA public TO intentlock_runtime;
GRANT SELECT ON tenants, users, memberships, sessions, audit_events TO intentlock_runtime;
GRANT INSERT ON sessions TO intentlock_runtime;
GRANT UPDATE (revoked_at) ON sessions TO intentlock_runtime;
GRANT UPDATE (password_hash) ON users TO intentlock_runtime;
GRANT INSERT ON audit_events TO intentlock_runtime;
```

Check effective grants, including inherited and PUBLIC privileges, before use. This setup has not been applied to the local database: the test user cannot create roles, so runtime-role isolation remains unverified. PostgreSQL table owners and administrators remain trusted. No existing privileges were revoked.


## Case authorization

Each protected request resolves the current session, active user and membership, then fetches current tenant-scoped role grants. Permissions are deny-by-default; role names do not bypass permission checks. `provision_role_definitions` is an explicit administrator operation that adds missing definitions and never assigns roles to users or removes existing grants. No development identities or roles are created on application startup.

| Role | Permissions |
|---|---|
| OPERATOR | `cases.read`, `drafts.create`, `proposals.create` |
| REVIEWER | `reviews.read`, `reviews.approve`, `reviews.reject` |
| AUDITOR | `audit.read`, `receipts.read` |
| Agent | Explicit agent scopes only; no approval, audit or dispatch tool |

`GET /api/v1/cases?limit=25&cursor=<uuid>` returns a bounded page (1–100) and an optional next cursor. `GET /api/v1/cases/{uuid}` returns a public projection. Both require a current session and `cases.read`; queries are restricted to the authenticated tenant and team, and an assigned case is visible only to its assigned membership. Inaccessible and nonexistent case IDs both return 404. Public results exclude contact destinations and internal notes. Missing permission returns 403; missing or revoked session returns 401; unavailable authorization or audit storage returns 503.

The reusable agent decision service accepts an agent identifier only from trusted server configuration; no public or model-supplied agent selector is implemented. It rechecks the human membership and permissions, agent tenant and active state, agent scope, tool allowlist and case scope. Allowed proposal-tool decisions remain `REVIEW`, never approval. Agent audit events are written within the caller's transaction; a future adapter must commit denial events before returning and fail closed if the audit write fails.

Case decisions record a correlation ID, safe reason and measured elapsed milliseconds, rounded up to the nearest millisecond. Denials are committed before returning; an audit failure fails the read closed. If the audit database itself is unavailable, a generic process warning is emitted without resource data. No sensitive case content is included in audit metadata.

The documented runtime role still needs separately reviewed read grants for authorization tables and public case data before these endpoints can use it. The existing runtime-role grants have not been changed or validated. A least-privilege deployment should restrict internal-note access to only the tenant and case ID columns needed for the existence check, rather than grant access to note content. The in-memory login throttle remains single-process and sees the Next proxy as the source; forwarded IP headers are not trusted. Revocations are rechecked on each request but are not serialized with reads already in flight. Resource mutations and final authorization under transaction locks are later milestones.

The eight REST read scenarios were run against PostgreSQL; redacted observations are recorded in `docs/evidence/phase-2-3-rest.json` separately from the expected-results fixture CSV. The mock outbox table does not yet exist, so a row count was not queried.


Migration `0006_authorization_reasons` extends the audit reason allowlist; apply it to a chosen database with Alembic before using the case endpoints. The Phase 2.3 local PostgreSQL suite passed 53 tests. The project-owned Alembic path-separator warning was corrected; remaining Python 3.14 deprecation warnings originate in the installed FastAPI and Starlette dependencies. No matrix scenarios beyond the eight recorded reads were executed.
