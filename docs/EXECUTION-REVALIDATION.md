# Execution-time revalidation

Phase 3.2 provides an internal PostgreSQL transaction boundary for future dispatch. It has no HTTP endpoint, outbox, receipt or delivery. A previous approval is not sufficient authority: membership, role, agent, case, contact or policy can change between review and execution (a time-of-check/time-of-use race).

```mermaid
sequenceDiagram
    participant Caller as Trusted internal caller
    participant Guard as Revalidation service
    participant DB as PostgreSQL
    Caller->>Guard: authenticated dispatcher identity, proposal ID, transactional continuation
    Guard->>DB: begin; acquire tenant gate and ordered row locks
    Guard->>DB: resolve authoritative identities, grants, proposal, review and resources
    Guard->>DB: compare snapshot, current state and database wall clock
    alt rejected, stale, expired or unavailable
        Guard->>DB: state transition when authorized and required audit
        Guard-->>Caller: redacted decision and reason
    else valid
        Guard->>Caller: invoke trusted database-only continuation inside transaction
        Guard->>DB: recheck bound context, audit and wall clock; commit together
        Guard-->>Caller: no reusable authorization result
    end
```

The caller must provide an idle SQLAlchemy session and a server-authenticated dispatcher identity, never an identity, draft or destination supplied by a model or client. The dispatcher must be an active user and member with both the `DISPATCHER` role and `dispatch.execute` permission; neither is granted to ordinary users automatically. The continuation receives the immutable snapshot through an ephemeral view which is invalidated on return. It must be trusted internal code, use the supplied transaction for database work only, perform no network or external I/O, and return no data. Ordinary SQLAlchemy session and connection commits are rejected while it runs. This is not a sandbox against malicious code using raw DBAPI connections or other processes. A future dispatcher must establish its own authenticated internal identity and safely integrate its outbox write here; a successful return cannot authorize later work.

| Bound input | Current check | Changed result |
|---|---|---|
| Requester and reviewer | Active user/member, matching identity, version and current grants; reviewer is independent | DENY / MEMBERSHIP_INACTIVE, REQUESTER_FORBIDDEN or REVIEWER_FORBIDDEN |
| Agent | Active, snapshot version and both required scopes | DENY / AGENT_INACTIVE or AGENT_SCOPE_MISSING; STALE / AGENT_CHANGED |
| Contact | Same tenant and identity, version, verified/active status and exact destination | STALE / CONTACT_CHANGED; authorized caller gets masked old/new values |
| Case | Same tenant, contact, version, open status, team and assignment | STALE / CASE_CHANGED |
| Policy | Exactly one valid active policy; identity, revision and allowed operation match | STALE / POLICY_CHANGED or ERROR / POLICY_UNAVAILABLE |
| Proposal and review | Approved proposal, immutable independent approval and consistent snapshot; database clock before expiry | DENY / NOT_APPROVED, ERROR / SNAPSHOT_INVALID, or EXPIRED / EXPIRED |

The incremental `0010_execution_revalidation` migration binds assignment details for new snapshots using a database trigger and extends privacy-safe execution audit references. Existing snapshot data is preserved; historical assignment values remain unknown. Current case version and assignment are still checked. Approved proposals can transition to STALE, EXPIRED or DENIED; an old approval cannot be reused, and reapproval requires a fresh proposal. No transition records a send. Original reviews and snapshots remain immutable. Audit events and state transitions are atomic; audit persistence failure rolls back the continuation and state change. Audit decisions store DENY for STALE and EXPIRED, alongside the specific reason; the internal return retains the more specific decision.

## Locking and limits

Proposal creation, review and execution acquire the tenant `FOR KEY SHARE` gate first. Execution then locks users and memberships in stable ID order, membership roles, roles, role permissions and permissions, proposal (`FOR UPDATE`), review and snapshot, agent and scopes, case, contact and policy rows. The tenant gate coordinates policy revision insertion, whose database trigger locks the tenant. At PostgreSQL READ COMMITTED, a second policy query after locking catches a replacement committed during the first query's wait. Existing granted rows cannot be revoked until the guarded transaction finishes; concurrent committed revocations and resource changes are re-read after lock waits. The database wall clock is read after acquiring locks and again after the continuation and audit. Exact expiry is rejected; expiry during the continuation rolls back its database changes.

These guarantees require writers to respect the documented order. Arbitrary SQL with a conflicting order can still deadlock; PostgreSQL aborts a participant, which must be treated as failure. There is a small interval between the final clock check and commit. Phase 3.3 must enforce expiry atomically at the actual outbox write and design safe retries and idempotency; this milestone does not establish delivery authorization after commit. Direct database owners and arbitrary in-process code are trusted, and a separate least-privilege runtime database role remains unverified.

## Local synthetic demonstrations

First apply `0010` to the intended local development database explicitly using the normal Alembic command. The following commands are optional; none is run at application startup. Each creates a fresh dedicated synthetic tenant, synthetic non-login identities, and new records. It does not modify existing demo accounts or their passwords. No message is sent. The utility verifies `APP_ENV=development`, local address, port and the explicitly selected `intentlock_dev` database before writing.

```powershell
Set-Location backend
.venv/Scripts/python -m scripts.execution_demo --database intentlock_dev --scenario unchanged
.venv/Scripts/python -m scripts.execution_demo --database intentlock_dev --scenario contact
.venv/Scripts/python -m scripts.execution_demo --database intentlock_dev --scenario policy
.venv/Scripts/python -m scripts.execution_demo --database intentlock_dev --scenario permission
.venv/Scripts/python -m scripts.execution_demo --database intentlock_dev --scenario restore
```

`restore` creates a fresh unchanged approved fixture in a new isolated tenant. It does not delete or rewrite prior immutable reviews, snapshots or audit history; repeated runs add synthetic records. Run `.venv/Scripts/python -m scripts.validate_execution_matrix` to reproduce the 14 internal ASCII/Unicode observations against `intentlock_test`, not development. These are not REST dispatch or outbox executions. Authenticated Phase 2.5 and 3.1 browser walkthroughs remain pending.
