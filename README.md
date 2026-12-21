# IntentLock — AI Agent Runtime Security Gateway

What happens when a customer's email changes after a reviewer approves an AI-generated reply? IntentLock is designed to stop the send, show what changed and require a fresh review.

**Status** · Design and acceptance criteria. Application implementation is pending. All examples use synthetic data and a mock outbox.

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
