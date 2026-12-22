# Independent review workflow

A reviewer with an active session, the `REVIEWER` role and the relevant current permission can inspect and decide another user's proposal within the same tenant. The requester cannot approve or reject their own proposal even if they also hold the reviewer role. Operator-only and auditor accounts cannot review. The browser sends only the decision and expected version; the server resolves the reviewer, tenant, destination and immutable draft. Approval does not send a message.

```mermaid
sequenceDiagram
    participant O as Operator
    participant API as IntentLock API
    participant DB as PostgreSQL
    participant R as Independent reviewer
    O->>API: Submit proposal with idempotency key
    API->>DB: Store pending proposal, snapshot and audit
    R->>API: View review queue and exact snapshot
    API->>DB: Check current reviewer grants and tenant scope
    R->>API: Approve or reject with version and key
    API->>DB: Lock, recheck session, authorization, state and deadline
    API->>DB: Commit review, transition and audit atomically
    API-->>R: Decision result; no delivery
```

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> APPROVED: independent approval
    PENDING --> REJECTED: independent rejection
    PENDING --> EXPIRED: database clock at or after deadline
    PENDING --> STALE: case, contact or policy changed
```

The review write locks the reviewer membership, proposal, case, contact and policy in that order, then rechecks current session and reviewer grants. It compares bound case, contact and policy versions, checks PostgreSQL `clock_timestamp()` after lock waits, and records one immutable review with the transition and redacted audit in a single transaction. The database rejects self-review records, mismatched versions, invalid transitions and duplicate reviews. A matching idempotent retry rechecks authorization and returns the accepted result; changed request contents conflict. Denials, including authenticated Origin or CSRF failures, are audited separately without token values and do not alter another user's proposal. Database or audit failures fail closed. Runtime-role grants remain unverified; role/scope revocations are rechecked but not serialized against in-flight requests. Future dispatch must revalidate all bound context and use its own transaction and authorization controls.

Revisions `0007_proposal_reviews`, `0008_tenant_constraint_name` and `0009_review_expiry_guard` add review storage, normalize a legacy constraint name and guard expiry without deleting data. Apply them only to the intended configured database:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Use `intentlock_test` separately for tests. For a local synthetic demonstration, sign in as an operator and create a proposal on an open case with a verified contact. In a separate browser profile, sign in as a reviewer from the same tenant, open Reviews, inspect the exact destination and draft, and choose Approve or Reject in the confirmation dialog. Approving does not send. Existing credentials are not modified by the migration.

Run the ten review matrix checks and generate redacted evidence from `backend` with:

```powershell
.\.venv\Scripts\python.exe -m scripts.validate_review_matrix
```

The exact-boundary tests use a frozen PostgreSQL clock function only inside a newly created, rolled-back synthetic test schema; no production test control exists. An absent outbox table is reported as unmeasured, not as a zero count. The authenticated browser workflow remains unverified in this phase.
