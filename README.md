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

The migration test is skipped if `INTENTLOCK_TEST_DATABASE_URL` is absent. Confirm it ran against the designated disposable PostgreSQL database before claiming migration verification. No SQLite substitute is used. A clean dependency installation remains pending. CI has not been observed. There is no real delivery, provider integration, authentication, case handling, policy enforcement or outbox yet; the mode endpoint describes the intended safe operating mode, not a completed workflow. The 120 matrix scenarios remain unrun.

The npm lockfile records the frontend dependency tree. `backend/requirements-windows.lock` records the locally installed Python 3.14 environment; a clean installation and cross-platform lock have not yet been validated. The API and Alembic load `backend/.env` without overriding process environment variables. Keep the port in your private `.env` consistent with your PostgreSQL service. The loader and process-variable precedence have been tested; a clean installation remains unverified.


## Identity storage

Migration `0002_identity_schema` adds users, memberships, tenant-scoped roles and role assignments, permissions, sessions, agents and agent scopes. Composite foreign keys prevent cross-tenant role and agent assignments and bind each session to its actual user membership. The migration extends the existing tenant table without resetting data. Apply it using `python -m alembic upgrade head` from `backend` after selecting the intended database.

The schema is storage only: authentication, session issuance, permission enforcement, fixture seeding and protected application routes are not implemented yet. `password_hash` stores a hash supplied by the future authentication service; the database does not hash passwords. The test suite migrates the designated test database and uses transaction rollback for its synthetic data. Never point `INTENTLOCK_TEST_DATABASE_URL` at development data.


## Enterprise resources

Migration `0003_enterprise_resources` adds tenant-scoped contacts, support cases and separate internal notes. Composite foreign keys prevent references to contacts, cases and memberships in another tenant. `PublicCase` explicitly projects public fields; `RestrictedNote` is a separate schema and does not itself authorize access. No resource API or authorization is provided yet.

Contacts and cases use SQLAlchemy optimistic version checking on ORM flush. PostgreSQL triggers require every UPDATE to advance the version by exactly one, including raw SQL and bulk updates; they also set `updated_at`. For raw SQL or bulk updates, callers must include both an expected-version predicate and `version = version + 1`, and verify the affected row count. The trigger rejects a missing increment but cannot prevent lost updates by blind SQL that increments without a predicate. Database owners can bypass triggers; direct database access remains trusted. Internal notes are separate and have no automatic version control.
