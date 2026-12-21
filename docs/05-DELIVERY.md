# Sequencing, acceptance and release

The six phases group the 20 sessions in 01-PRODUCT.md. The core must be useful without any cloud model. Each phase ends with a reproducible run command, a regression check and a short progress entry.

## Phase 1 · Sessions 01–02 · First Codex run

- Preflight the actual environment. Detect Python, Node, npm, Git, PostgreSQL and optional Docker. Use compatible supported versions, record exact choices and lock dependencies. No global installs or account changes. Use Windows PowerShell examples plus portable alternatives.
- Create the application layout from 02-BACKEND.md, project README, example configuration with dummy placeholders, FastAPI health and safe mode endpoints, Alembic baseline revision for tenants and an actual migration smoke test against a designated test DB. Add liveness, unavailable readiness and simulation tests. If PostgreSQL is missing, test the failure path and record integration as pending.
- Create a real Next.js shell with IntentLock navigation, mock outbox label, backend connectivity and mode indicator. Make the backend unavailable state useful. Avoid dummy activity, login bypasses and decorative landing pages. Frontend does not need a provider key.
- Include lint, type checking and test scripts. Add a minimal GitHub Actions workflow for offline checks with a PostgreSQL test service, read-only permissions and pinned reviewed actions. No real inference, secrets or deployment. Verify clean setup instructions. Report any CI status as unknown until actually observed.
- On an 8 GB laptop run Python tests, then frontend checks, then the frontend build sequentially. Use one backend worker. Stop the dev server before building. Avoid concurrent Docker Desktop and native database instances. Never stop unrelated processes. Report checked behavior and actual local ports, including PowerShell commands to initialize and stop the app.

## Phase 2 · Sessions 03–06 · Identity and proposal path

Implement schema, roles, synthetic seed, safe authentication, scoped read, strict proposal schema, simulation, policy and event minimization. Test the first 15 scenarios for both REST contexts. Strongly separate fixture-only controls from real application routes. A valid proposal must require review.

## Phase 3 · Sessions 07–10 · Complete the REST workflow

Deliver the independent review path, snapshot, local demo dispatch CLI, version checks and transactional mock outbox. Demonstrate both contact-change refusal and unchanged success. Run 60 REST rows with real PostgreSQL concurrency. Include fault injection for audit rollback.

## Phase 4 · Sessions 11–14 · Adapters

Run a real SDK client over stdio and enforce the same rules. Execute the 60 MCP-context rows through this path. Complete both cloud adapters against offline mocks. A live test is optional, separate and opt-in. Log no provider payloads.

## Phase 5 · Sessions 15–16 · UI verification

Finish screens and states from 04-UI.md. Test reset, expiry, stale state, unauthorized views, double-click and console errors. Record actual screenshots only after rendering. Mark browser-dependent checks pending if unavailable. Do not work around browser policy.

## Phase 6 · Sessions 17–20 · Evidence

Repeat concurrent tests with independent connections. Verify the 120-row CSV is unchanged. Save observed results outside fixtures with case ID, actual decision/reason, outbox delta, duration, pass/fail/skip and evidence link. Every ID must map to a concrete test, not a mocked expected response. Read outcomes from the service and database. Isolate each fixture and assert final counts. Test actual cross-tenant filtering separately from internal reason reporting. Re-run on a clean environment. Document limitations and record a demo. No performance or security percentage without denominator and test evidence.

## Release checklist

- [ ] Fresh install, migration, synthetic seed, login and simulation documented.
- [ ] No external sends and no network calls in simulation beyond required local services.
- [ ] Identity checks and permission changes tested during review and dispatch.
- [ ] Explicit tenant isolation, approved-content integrity and audit failure tests.
- [ ] All matrix rows accounted for. Publish pass, fail and skipped separately.
- [ ] Keyboard, responsive, contrast and screen-reader verification recorded honestly.
- [ ] GitHub checks verified at the exact revision when remote mode is enabled.
- [ ] Public README shows architecture, real demo evidence and limitations. No private handoff materials.
