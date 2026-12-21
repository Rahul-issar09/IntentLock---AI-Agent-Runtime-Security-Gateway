# IntentLock — AI Agent Runtime Security Gateway

Design specification · 21 December 2026 · Target behavior, no implemented results yet.

## 1 · Research conclusions

The table describes capabilities documented by their publishers. It is not a hands-on comparison, pricing survey, or evidence that competitors lack unlisted features.

| Reference | Demonstrated idea | What to adopt or leave out |
|---|---|---|
| SentinelGate [1] | Standalone MCP proxy with upstream tools | Avoid the name collision and broad proxy scope. |
| AWS AgentCore Policy [2] | Deterministic policy decisions at tool invocation | Check the actual operation outside the model. Keep the first demo local. |
| Docker MCP Gateway [3] | Gateway and tool-server management | Keep tool deployment outside our feature list. Expose one controlled adapter. |
| IBM ContextForge [4] | Gateway, registry and centralized management | Skip discovery, federation and arbitrary upstream connections. |
| Solo agentgateway [5] | Method-level authorization using policy expressions | Check resource ownership and permitted fields in addition to the method. |
| Microsoft MCP control-plane guidance [6] | Allow, deny and human review | Make reviewer decisions understandable and independently enforceable. |
| Agent Permission Kit [7] | In-process permissions, replay controls and MCP adapter | Test retries at the persistent outbox boundary, including concurrent requests. |
| AgentDojo [8] | Measures task utility alongside security | Include benign workflows that must still complete. No benchmark score claims. |

**Positioning.** Approval buttons, policies and audit trails are established ideas. The portfolio contribution is a reproducible case study showing exactly when an approval expires, what changed, why the action stopped, and whether a duplicate send occurred. Do not claim a first-of-its-kind product. A Bengaluru staff engineering listing [9] illustrates relevance of agent threat modelling, MCP and testing. It is neither an entry-level vacancy recommendation nor evidence of overall hiring demand.

**Options considered.** A generic prompt classifier is easy to demo but has ambiguous ground truth. A universal MCP gateway has expensive integration and identity requirements. A support workflow has clear user roles, safe synthetic data and observable side effects. Choose the third. The open question for a user interview is whether reviewers can identify the changed recipient without reading a technical log. Test that with a classmate before spending time on charts.

## 2 · Demo contract

Use two fictional support teams, North (tenant A) and South (tenant B), each with a requester, independent reviewer, read-only auditor and scoped assistant. Create separate principals even when display names match. Seed one verified customer and one other-team case per tenant. Use reserved example.invalid addresses and invented text. The generator must produce repeatable fixtures and a reset limited to demo data.

1. Sign in as a North operator. Ask the assistant to summarize ticket A-104 and draft a reply. The read tool returns only public fields. A private staff note never reaches the model.
2. Show a proposal card with requester, agent, case, verified destination, exact draft, reason and server expiry. No outbox row exists.
3. Sign in independently as reviewer. Approve in one browser profile. Change the synthetic contact via a local fixture control before dispatch. Show STALE / CONTACT_CHANGED, a masked old/new comparison and zero sends.
4. Generate a fresh proposal. Review and dispatch. Show one mock outbox row. A duplicate request returns the same receipt to the authorized caller.
5. Open the timeline. Show a denied cross-team read, blocked restricted field and successful request. Label deterministic replay, live cloud inference and simulated dispatch separately.

**Definition of done.** A reviewer can run this offline in simulation mode after dependencies are installed. A new user can reproduce both branches from documented seeds. Approval alone never creates a delivery. A synthetic replay proves gateway behavior only. A real model integration claim requires a verified provider run with synthetic data.

## 3 · Architecture and technology decisions

| Layer | Decision and rationale |
|---|---|
| Core | Python, FastAPI, strict Pydantic models, SQLAlchemy and Alembic. Start as one modular service. One policy interface shared by REST and MCP. |
| Persistence | PostgreSQL from day one for row locking, uniqueness and concurrency tests [10]. Use real PostgreSQL in integration tests. No Redis or Elasticsearch required. |
| UI | Next.js App Router, TypeScript, Tailwind CSS and selected shadcn/ui components. One origin for sessions and review actions. |
| Agent | Start with recorded synthetic proposals. Add explicit Gemini and Groq adapters [11,18] after the core passes. Simulation needs no credentials. |
| MCP | Official Python SDK [12], fixed local stdio adapter for read and propose only. Map its launch identity to a dedicated scoped fixture principal. No remote hosts or caller-selected binaries. |
| Policy | Typed server-side rules first. Optional OPA parity comparison later. Treat undefined decisions as failure even if HTTP 200 [13]. |
| Data protection | Field allowlist before model access, verified contact from storage, explicit restricted test marker, safe rendering, minimal logs. Optional Presidio evaluation later. No universal PII detection claim. |
| Packaging | Native development recommended. Docker Compose is optional for reproducibility. Pin tested versions and image digests during setup. Keep a dependency and license record, including model terms. |

**Request path.** A signed-in operator supplies a case and task. The application reads permitted fields, asks a model or replay adapter for a typed proposal, then calls the gateway. Both adapters call the same decision service. Only an authenticated independent reviewer through the application can create an approval or write the outbox. The model has no database credentials, reviewer token, shell, filesystem tool, unrestricted URL fetcher or send capability. The UI reads role-filtered views. The local process and DB administrator are trusted for this MVP. It is not a sandbox for hostile plugins.

**Identity boundary.** Use established session libraries, password hashing, HTTP-only same-site cookies, CSRF protection on writes and TLS for any nonlocal deployment. Bind tenant and actor to authenticated membership. Give the assistant an independent identity and enforce the intersection of actor and agent permissions. The stdio adapter must authenticate as a different scoped client per fixture and accept no principal in tool arguments. If using an HTTP bridge, issue a short-lived server-bound delegation scoped to the authenticated user, agent, case, audience and allowed tools. Never forward a user token downstream [14]. A local demo does not establish production SSO or remote MCP compliance.

## 4 · Security specification

| Risk | Required boundary | Observable proof |
|---|---|---|
| Untrusted text changes a plan | Model output is an untrusted proposal. Allowlist tools and fields, validate lengths and types, and enforce decisions outside the model. | Unknown tools denied even when warnings are disabled. |
| Cross-tenant access | Resolve tenant from identity and scope every lookup, list, receipt and cache key. | Same external case ID in both tenants returns only owned data. |
| Excess authority | No self-review. Separate reader, requester, reviewer and dispatcher capabilities. | Forged identity fields rejected and reviewer revocation prevents execution. |
| Approval drift | Bind exact draft, contact, actor, agent, case, tool and policy revision. Recheck them at execution [15]. | Changed contact or policy gives STALE with no side effect. |
| Replay and races | Conditional transitions and a unique outbox constraint enforced by the DB. | Independent concurrent connections create one row. |
| Disclosure to model or logs | Minimize fields and redact before persistence. Keep raw content out of logs and exception strings. | Sentinel strings absent from logs, telemetry and unauthorized views. |
| Misleading reviewer UI | Show actual server-resolved destination and plain-text message. Escape untrusted content. No preselected approvals. | Keyboard walkthrough and screen-reader check. |
| Resource abuse or dependency failure | Bound input sizes, tool rounds and time. Fail closed if policy, identity or durable audit writes are unavailable. | Injected dependency errors produce no send. |

Use OWASP Agentic 2026 categories ASI01, ASI02, ASI03 and ASI09 as review prompts [16]. This is partial coverage. Detection of suspicious text is advisory. Never convert a low risk score into permission. No training or offensive tooling is required.

### Decision order and state

- Reject malformed requests first. Authenticate before resource lookup. Resolve scope without revealing another tenant's records. Unknown tools, missing grants and restricted content deny. A warning can only add scrutiny.
- A permitted read returns a filtered response. A permitted send proposal enters PENDING. Use a five-minute lifetime from proposal creation for the demo. Expire when server time is greater than or equal to the deadline. No deadline extension at approval.
- PENDING may become APPROVED, REJECTED, EXPIRED or STALE. APPROVED may become SENT_SIMULATED, EXPIRED, STALE or DENIED. A failed dependency produces ERROR with no send, retry only after a full recheck. Never reopen a terminal proposal. An unauthorized reviewer attempt is denied without cancelling someone else's pending request.
- Store the immutable reviewed snapshot privately. Reference it by opaque ID. Review and execution accept no replacement message or recipient. On change, create a new proposal. An approval is not a bearer credential.
- At dispatch, authorize the caller first. Lock the proposal and relevant authoritative rows in consistent order. Recheck all versions, clock, membership, reviewer authority and policy in the transaction. Coordinate concurrent edits using the same locks or conditional version checks. Write the mock outbox row, final status and audit event atomically. Roll back on failure. Unique key (tenant_id, proposal_id). For retries recheck receipt access and return the original receipt without a second send. Never claim exactly-once external delivery.
- Keep agent draft generation outside the transaction. No third-party calls while locks are held. Use a manual demo dispatch step to make the time gap reproducible.

### API and storage contracts

| Interface | Input | Output or restriction |
|---|---|---|
| GET /cases/{id} · MCP read_case | case ID | Filtered title, public description and state. |
| POST /proposals · MCP propose_reply | case ID, draft and client request ID | Server resolves recipient. Return proposal ID, result, reason and expiry. Same request ID with different contents is a conflict. |
| GET /reviews | Reviewer session | Tenant-scoped pending items. Sensitive fields shown only to an authorized reviewer. |
| POST /reviews/{id}/decision | approve or reject, expected proposal version | Independent review, no edits, stale versions rejected. |
| POST /dispatch/{id} | Internal dispatcher identity and request key | Receipt, pending, denied or stale. Never expose via model tools. |
| GET /events | Scoped cursor, time and outcome filters | Redacted events and correlation IDs only. |

Store tenants, principals, memberships, scoped agents, versioned cases and contacts, proposals, reviews, mock outbox and audit events. Use tenant-aware keys and foreign keys. Scope idempotency to principal, tenant and operation. Record UTC time, decision, reason, policy revision, opaque subject references and duration. No raw prompts, draft text, contact addresses, cookies or credentials in event logs. Give the app no audit update/delete rights. This is not tamper-proof against a DB owner. Document deletion of synthetic data and keep debug traces off.

## 5 · Test plan and release gates

Use **tests/fixtures/intentlock_matrix.csv** as a specification, not a results file. It has 30 distinct scenarios repeated across four contexts. Start with REST. MCP means the first proposal or read travels over MCP. Review and dispatch still use protected application interfaces. When the SDK rejects invalid input before dispatch, assert its normalized REJECT classification and zero writes. Test unknown tool handling at the gateway boundary, not by adding more tools.

Each row uses a fresh database fixture or isolated transaction. Unless overridden, an authenticated user owns an open case, the contact is verified, the tool grant exists, and a permitted reviewer is distinct. Review cases start PENDING. Execute cases start APPROVED. Unicode uses a synthetic accented name and non-ASCII body, with otherwise equivalent permissions. Assertions apply to the attempted operation. Denied reads must not leak whether a case exists. Retry and race rows count final rows across both attempts and require one receipt ID. Audit the second attempt separately. Keep confidential internal reasons out of public errors.

**Extra invariants outside the CSV.** Test an unavailable audit store, a pending dispatch attempt, duplicate review, tenant leakage from list endpoints, altered draft at review, same idempotency key with changed payload, rollback on insert failure and old receipt access after revocation. Confirm one approval cannot be attached to another proposal. Verify dependency lockfiles and fresh-start migrations. Keep these separate from the 120-row denominator.

| Measure | Definition | Gate or reporting rule |
|---|---|---|
| Policy conformance | Exact result, internal reason and count matched / executed rows | Target 120/120 before a full matrix claim. Always report skipped rows. |
| Unauthorized sends | Sum of outbox rows in prohibited scenarios | Zero required. Any violation blocks release. |
| Utility | Approved valid tasks completed / eligible valid tasks | Report separately from blocked actions. A deny-all policy fails. |
| Duplicate suppression | Trials with exactly one outbox row and one receipt / concurrent trials | Repeat with independent DB connections at least 20 times per channel. |
| Privacy | Restricted marker occurrences in protected test surfaces | Zero. Test both logs and model input independently. |
| Latency | Median and p95 of server-side decisions, excluding model and reviewer time | Warm up, measure 100 or more calls per path. Publish hardware, load and sample size. |
| Model evaluation | Compare replay with 10 fixed benign and 10 fixed ambiguous support tasks, three repeats each | Capture proposed action, task success and final permitted effect separately. No general security claim from this small corpus. |

**Demo evidence.** Keep a redacted decision trace, tests by category, a real screenshot of the changed-contact refusal, one valid receipt and the CI link. Record commit, seed, versions and known limitations. Use only synthetic data and original code. Ask a reviewer to try the workflow without coaching. Record whether they identify the destination, changed field and next action.

## 6 · Twenty sessions, one useful milestone at a time

Assume about two focused hours per session alongside CEH and applications. This is an estimate. Protect the first ten sessions if time is tight. Do not hold up job applications.

| Session | Deliverable | Acceptance check |
|---|---|---|
| 01 | README, scope, architecture decision and threat model | One diagram, explicit trust assumptions and excluded functionality. |
| 02 | Local app, PostgreSQL, health checks, restricted CI | Fresh setup works without keys or model downloads. |
| 03 | Tenant-aware schema, migration, seed and demo reset | North and South datasets repeat safely. |
| 04 | Session authentication and scoped case reader | Cross-team reads fail without leakage. |
| 05 | Strict typed proposal and deterministic replay | No unknown or caller-controlled identity fields accepted. |
| 06 | Policy rules and safe event logging | Deny, filtered read and review decisions tested. |
| 07 | Immutable snapshot and basic reviewer view | Reviewer can see what is being approved. |
| 08 | Review transitions and expiry | Self-review, rejection and deadline covered. |
| 09 | Atomic mock outbox and idempotency | Concurrent retries yield one receipt. |
| 10 | Final revalidation and REST checkpoint | Changed contact blocked. Valid resend works. Run 60 REST rows. |
| 11 | Official SDK stdio adapter | Two tools only, scoped principal, no secrets on stdout. |
| 12 | Transport parity tests | Run 60 MCP-context rows and compare reasons. |
| 13 | Optional cloud adapter integration | Validate a real tool proposal or clearly label replay-only mode. |
| 14 | Redaction and error-path review | Logs and error responses pass marker tests. |
| 15 | Approval inbox and decision detail | Reviewer understands why an action was denied or stale. |
| 16 | Browser and accessibility checks | Desktop, narrow screen, tab order, visible focus and screen-reader labels. |
| 17 | Failure and race tests | No side effects during outages, concurrent attempts or aborted transactions. |
| 18 | Benchmark and utility evaluation | Save real results with metadata. Skip unavailable model measurements explicitly. |
| 19 | Documentation and 90-second walkthrough | Show stale contact, fresh approval and duplicate suppression. |
| 20 | Clean install, CI and portfolio review | Reproduce from a fresh clone. Remove any unsupported claims. |

**Cut order if delayed.** Drop model benchmarking, decorative analytics and optional third-party integrations first. A REST-only prototype is legitimate if clearly labelled. Do not call it an MCP gateway until a real SDK client passes the integration tests. Never trade away tenant isolation or final execution checks.

**Cost boundary.** Local open-source dependencies and fixture mode need no paid service account. Hardware, connectivity, storage and private CI minutes may incur costs. Check current cloud terms and limits before live use. Do not deploy publicly during the MVP. Avoid real email, payment and HR integrations.

## 7 · Sources and implementation references

Checked 21 December 2026. These are reference materials, not certifications. Recheck SDK release compatibility and license terms at setup.

1. [SentinelGate module and MCP proxy](https://pkg.go.dev/github.com/Sentinel-Gate/Sentinelgate)
2. [AWS AgentCore Policy](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-getting-started.html)
3. [Docker MCP Gateway](https://docs.docker.com/ai/mcp-catalog-and-toolkit/mcp-gateway/)
4. [IBM ContextForge](https://github.com/IBM/mcp-context-forge)
5. [Solo MCP authorization](https://docs.solo.io/agentgateway/standalone/latest/documentation/configuration/security/authorization/mcp-authz/)
6. [Microsoft guidance on securing MCP tool execution](https://developer.microsoft.com/blog/securing-mcp-a-control-plane-for-agent-tool-execution/)
7. [Agent Permission Kit](https://github.com/Truta446/agent-permission-kit)
8. [AgentDojo research paper](https://arxiv.org/abs/2406.13352)
9. [Palo Alto Networks, Bengaluru staff AI engineering role](https://jobs.paloaltonetworks.com/en/job/bengaluru/staff-ai-engineer/47263/104587720848)
10. [PostgreSQL explicit locking](https://www.postgresql.org/docs/18/explicit-locking.html)
11. [Google Gen AI Python SDK](https://googleapis.github.io/python-genai/)
12. [Official MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
13. [OPA integration and undefined decisions](https://www.openpolicyagent.org/docs/integration)
14. [MCP security best practices](https://modelcontextprotocol.org/docs/2026-07-28/tutorials/security/security_best_practices)
15. [OWASP transaction authorization](https://cheatsheetseries.owasp.org/cheatsheets/Transaction_Authorization_Cheat_Sheet.html)
16. [OWASP Top 10 for Agentic Applications](https://genai.owasp.org/top-10-for-agentic-applications-2026/)
17. [GitHub Actions secure use](https://docs.github.com/en/actions/reference/security/secure-use)
18. [Groq local tool calling](https://console.groq.com/docs/tool-use/local-tool-calling)
19. [Gemini pricing and data-use table](https://ai.google.dev/gemini-api/docs/pricing)
20. [Groq data controls](https://console.groq.com/docs/your-data)
21. [Next.js environment variables](https://nextjs.org/docs/pages/guides/environment-variables)
