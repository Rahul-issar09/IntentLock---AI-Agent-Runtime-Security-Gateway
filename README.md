# IntentLock — AI Agent Runtime Security Gateway

IntentLock is an in-development security gateway for AI-assisted enterprise workflows. It is designed to keep authorization, tenant boundaries and human review under server control, even when an AI agent proposes an action.

**Current status: Phase 3.2.** The synthetic enterprise environment, authenticated case workspace, simulated proposals, independent human review and internal execution-time revalidation are implemented. Dispatch and a working mock outbox remain future milestones. All demo data is synthetic.

## What works today

- **Tenant-scoped access:** server-side role and permission checks restrict case reads by tenant, team and assignment. Agent identities have explicit permission scopes.
- **Secure local sessions:** Argon2id password hashes, HttpOnly session cookies, expiration, revocation, CSRF checks and generic authentication errors.
- **Synthetic enterprise data:** two isolated tenants with fictional accounts, contacts, support cases, agents and restricted internal notes. The explicit seed preserves existing credentials.
- **Authenticated workspace:** a responsive login, dashboard and protected case views backed by the API, with search, filters, pagination and session handling.
- **Policy and proposals:** a server-selected scoped agent and an active tenant policy are checked before an immutable proposal snapshot is created. Every permitted reply proposal requires independent human review. Approval records a decision and never dispatches a message.
- **Execution revalidation:** a transaction-bound internal service checks current authority, approval, versions, policy and expiry before any future dispatch continuation. It cannot send messages. See [execution revalidation](docs/EXECUTION-REVALIDATION.md).
- **Simulation-first development:** the current setup needs no model download, provider key, paid service or external delivery.

The application uses FastAPI and SQLAlchemy with PostgreSQL on the backend, and Next.js and TypeScript on the frontend. The development profile is intended to run on an 8 GB laptop.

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

The [test matrix](tests/fixtures/intentlock_matrix.csv) specifies 30 scenarios across two tenants and two interfaces. Phase 2.6 observed matching decisions and reasons for 28 REST scenarios; Phase 3.1 observed ten additional review decisions and reasons. The two unknown-tool cases are exercised at the trusted boundary, not over REST. Because the mock outbox does not exist, those 38 full matrix outcomes are recorded as SKIPPED rather than claiming a measured zero-send count. Two unknown-tool REST cases are separately skipped as unexpressible; the remaining 80 scenarios are not run. The default simulation is designed to require no cloud credentials or local model.


## Reproduce REST security evidence

With the private test URL configured for the separate local `intentlock_test` database on port 5433, run from the repository root:

```powershell
Set-Location backend
.venv/Scripts/python -m scripts.validate_rest_matrix
```

The command runs isolated PostgreSQL-backed tests and writes sanitized [JSON](docs/evidence/phase-2-6-rest.json) and [Markdown](docs/evidence/phase-2-6-rest.md) reports. A successful command means the selected tests ran without detected failures; it does not mean every matrix outcome passed. See [security validation](docs/SECURITY-VALIDATION.md) for evidence sources and limitations.

## Local development on Windows

Prerequisites: Python 3.14, Node.js 24, npm and a local PostgreSQL service. Install these independently; no Docker, model, GPU, provider key or paid service is required. Use a PostgreSQL role with permission to create tables in two separately created databases, `intentlock_dev` and `intentlock_test`. Preserve existing development data; use only the designated disposable test database for tests. The test migration only accepts a distinct database whose name ends in `_test`; it applies a migration and does not reset it.

From PowerShell at the repository root, configure your own local PostgreSQL URLs in your session. Replace placeholders with credentials you created locally; never commit them. The API and Alembic load `backend/.env` automatically; process environment variables take precedence.

```powershell
python -m venv backend/.venv
backend/.venv/Scripts/python -m pip install -r backend/requirements.txt
# Configure DATABASE_URL and INTENTLOCK_TEST_DATABASE_URL in private backend/.env.
# Set a private random SESSION_SECRET of at least 32 characters in that file.
# For an ephemeral local session secret instead (sessions end on restart):
$intentlockSecretBytes = New-Object byte[] 48
$intentlockRng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $intentlockRng.GetBytes($intentlockSecretBytes)
    $env:SESSION_SECRET = [Convert]::ToBase64String($intentlockSecretBytes)
} finally {
    $intentlockRng.Dispose()
}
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
.venv/Scripts/python -m pip check
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m pytest -q
Set-Location ../frontend
npm run lint
npm run typecheck
npm run test
npm run build
npm audit --audit-level=low
```

The database tests require `INTENTLOCK_TEST_DATABASE_URL` to designate the separate PostgreSQL `intentlock_test` database. The test migration applies incremental migrations; it does not reset the development database. Never point the test URL at development. The npm lockfile records the frontend dependency tree; `backend/requirements-windows.lock` records the Windows Python environment. Keep `.env`, passwords and personal settings private. No real delivery, external model or paid provider is used.

## Synthetic workspace

After migrating the local `intentlock_dev` database on port 5433, run the following explicitly from `backend`:

```powershell
.venv/Scripts/python -m scripts.seed_demo
```

The seed adds a default active policy only when a synthetic tenant has no policy revisions; it never replaces an existing policy. Run it again after upgrading an existing seeded environment to add missing default policies. The seed prompts without echo for a separate password (at least 16 characters) for each new synthetic account. It creates only missing deterministic fixtures and does not overwrite existing credentials. Each tenant has four operators, two reviewers, one auditor, two scoped agents, 30 fictional contacts, 50 cases and 20 restricted notes. The tenant identifiers are `intentlock-demo-north` and `intentlock-demo-south`. Logins follow `north.operator1@example.invalid` through `north.operator4@example.invalid`, `north.reviewer1@example.invalid`, `north.reviewer2@example.invalid` and `north.auditor1@example.invalid`; replace `north` with `south` for the other tenant. Use the password entered for that account during seeding.

An earlier seed run accepted one shared password; it does not change existing hashes on rerun. To assign distinct passwords to existing demo accounts, explicitly run the following for each chosen synthetic login; the password is read privately, and that account's existing sessions are revoked. This command refuses non-development environments and any database other than local `intentlock_dev` on port 5433. It is never run automatically.

```powershell
.venv/Scripts/python -m scripts.reset_demo_password north.operator1@example.invalid
```

Sign in at `/login`. Operators see only cases allowed by their tenant, team and assignment, and the overview aggregates that same authorized scope. Reviewers can open the independent review queue; auditors see their real roles but the audit interface remains future work. Search, status and priority filters, pagination, session expiry and logout are connected to the backend. The browser stores no session token in local storage. Operators can generate a deterministic simulated reply, edit it and submit it for review from a permitted case. The server returns a pending proposal and its expiry; proposal creation itself does not approve or send a message.



## Identity storage

Migration `0002_identity_schema` adds users, memberships, tenant-scoped roles and role assignments, permissions, sessions, agents and agent scopes. Composite foreign keys prevent cross-tenant role and agent assignments and bind each session to its actual user membership. The migration extends the existing tenant table without resetting data. Apply it using `python -m alembic upgrade head` from `backend` after selecting the intended database.

Authentication, server-side sessions, permission enforcement, fixture seeding and protected case routes are implemented. The authentication service hashes passwords before storing them in `password_hash`; the database does not hash passwords itself. The test suite migrates the designated test database and uses transaction rollback for its synthetic data. Never point `INTENTLOCK_TEST_DATABASE_URL` at development data.


## Enterprise resources

Migration `0003_enterprise_resources` adds tenant-scoped contacts, support cases and separate internal notes. Composite foreign keys prevent references to contacts, cases and memberships in another tenant. `PublicCase` explicitly projects public fields; `RestrictedNote` is a separate schema and does not itself authorize access. Scoped case read endpoints apply server-side authorization.

Contacts and cases use SQLAlchemy optimistic version checking on ORM flush. PostgreSQL triggers require every UPDATE to advance the version by exactly one, including raw SQL and bulk updates; they also set `updated_at`. For raw SQL or bulk updates, callers must include both an expected-version predicate and `version = version + 1`, and verify the affected row count. The trigger rejects a missing increment but cannot prevent lost updates by blind SQL that increments without a predicate. Database owners can bypass triggers; direct database access remains trusted. Internal notes are separate and have no automatic version control.


## Security persistence foundation

Migration `0004_security_foundation` adds tenant-scoped `security_policies`, `action_proposals`, `proposal_snapshots` and `audit_events`. A policy revision has immutable content and an author; only its active flag may change. Revisions increase per tenant and a partial unique index permits at most one active revision. The proposal policy service validates active configuration against `PolicyConfig`; future execution must revalidate the active revision before any action.

A proposal starts as `PENDING`; PostgreSQL sets its five-minute deadline. The database guards the implemented review transitions; the review service authorizes them. Delivery transitions remain future work. A tenant, actor, operation and request key have a unique constraint. The proposal service computes a canonical request fingerprint, compares it on retries and rejects changed payloads. This storage constraint alone is not replay protection for execution.

Each committed proposal requires one immutable snapshot, bound to its tenant and checked against the current stored contact, case, agent, membership and policy when inserted. Snapshot and audit UPDATE, DELETE and TRUNCATE are blocked by PostgreSQL triggers. Triggers also protect policy history. These controls constrain ordinary application SQL, including when the current demo database user owns the tables; a database administrator or table owner who can disable triggers remains trusted. A separate runtime role with only the required audit INSERT and SELECT privileges is still needed and has not been provisioned or validated; migrations must use a distinct privileged role. Do not grant the runtime role table ownership, UPDATE, DELETE, TRUNCATE or trigger-management privileges.

Audit metadata is limited to known channel and operation values, reason codes are enumerated, and user content is not accepted as metadata. The database cannot prevent a privileged writer from misusing other fields outside this contract; the future application must validate through `AuditMetadata` and never log prompts, addresses, credentials, notes or drafts. Indexes cover proposal status and expiry, tenant audit time, correlation ID, tenant actor/agent time, policy revisions and scoped idempotency. No real delivery or dispatch endpoint exists yet.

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

`GET /api/v1/cases?limit=25&cursor=<uuid>` returns a bounded page (1–100) and an optional next cursor; optional `q`, `status`, and `priority` filters are applied server-side. `GET /api/v1/cases/summary` aggregates the same authorized scope. `GET /api/v1/cases/{uuid}` returns a public projection. Both require a current session and `cases.read`; queries are restricted to the authenticated tenant and team, and an assigned case is visible only to its assigned membership. Inaccessible and nonexistent case IDs both return 404. Public results exclude contact destinations and internal notes. Missing permission returns 403; missing or revoked session returns 401; unavailable authorization or audit storage returns 503.

The reusable agent decision service accepts an agent identifier only from trusted server configuration; no public or model-supplied agent selector is implemented. It rechecks the human membership and permissions, agent tenant and active state, agent scope, tool allowlist and case scope. Allowed proposal-tool decisions remain `REVIEW`, never approval. Agent audit events are written within the caller's transaction; a future adapter must commit denial events before returning and fail closed if the audit write fails.

Case decisions record a correlation ID, safe reason and measured elapsed milliseconds, rounded up to the nearest millisecond. Denials are committed before returning; an audit failure fails the read closed. If the audit database itself is unavailable, a generic process warning is emitted without resource data. No sensitive case content is included in audit metadata.

The documented runtime role still needs separately reviewed read grants for authorization tables and public case data before these endpoints can use it. The existing runtime-role grants have not been changed or validated. A least-privilege deployment should restrict internal-note access to only the tenant and case ID columns needed for the existence check, rather than grant access to note content. The in-memory login throttle remains single-process and sees the Next proxy as the source; forwarded IP headers are not trusted. Revocations are rechecked on each request but are not serialized with reads already in flight. Resource mutations and final authorization under transaction locks are later milestones.

The eight REST read scenarios were run against PostgreSQL; redacted observations are recorded in `docs/evidence/phase-2-3-rest.json` separately from the expected-results fixture CSV. The mock outbox table does not yet exist, so a row count was not queried.


Migration `0006_authorization_reasons` extends the audit reason allowlist; apply it to a chosen database with Alembic before using the case endpoints. The Phase 2.3 local PostgreSQL suite passed 53 tests; later test results are recorded in the private progress tracker. The project-owned Alembic path-separator warning was corrected; remaining Python 3.14 deprecation warnings originate in the installed FastAPI and Starlette dependencies. The Phase 2.5 proposal observations are recorded separately in `docs/evidence/phase-2-5-rest.json`; the matrix remains an expected-results fixture.


## Drafts and pending proposals

`POST /api/v1/drafts` accepts only `case_id` and task `draft_reply`. It checks the authenticated operator, the server-selected tenant agent and active policy, then returns a deterministic reply labelled `simulation`. The suggestion uses no private notes, destination or external AI service. Generation happens after the authorization audit transaction has committed.

`POST /api/v1/proposals` accepts only `case_id` and exact plain-text `draft` (up to 2,000 Unicode characters), plus an `Idempotency-Key` header. Both write endpoints require the configured Origin and session-bound `X-CSRF-Token`. The server resolves the agent, recipient and policy, checks current tenant, team, assignment and permissions, and returns `proposal_id`, `decision: REVIEW`, `reason: REVIEW_REQUIRED`, `status: PENDING` and the server-set `expires_at`. A matching retry returns the original proposal; a changed payload with the same key returns 409 after authorization is rechecked. No model output can approve or send.

Proposal, immutable snapshot and redacted policy audit are committed together. Denial decisions are committed before their response; database or audit failure fails closed. Audit references the immutable policy revision through its policy ID and excludes raw drafts and contact addresses. Request-schema failures return a generic 422 before policy evaluation and are not claimed as tenant policy audit events. The restricted-content rule currently detects the explicit synthetic `PRIVATE_TEST_42` marker; it is not general-purpose data-loss prevention. The separate least-privilege runtime database role and grants remain unverified.


## Independent review

A separate reviewer can open `/reviews`, inspect the server-resolved destination and immutable draft, and approve or reject with confirmation. Reviewer permissions, tenant isolation, separation of duties, expiry, versioning and idempotency are enforced by the backend. Approval never sends a message. Apply migrations through `0009_review_expiry_guard` before using the review endpoints. See the [review workflow](docs/REVIEW-WORKFLOW.md) for the sequence, migration and demonstration.
