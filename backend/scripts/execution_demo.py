"""Explicit local-only demonstration with new, isolated synthetic records."""

import argparse
import os
import sys
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.authorization import provision_role_definitions
from app.database import get_engine
from app.execution_revalidation import DispatcherIdentity, revalidate_and_continue
from app.models import (
    ActionProposal,
    Agent,
    AgentScope,
    Contact,
    Membership,
    MembershipRole,
    Permission,
    ProposalReview,
    ProposalSnapshot,
    Role,
    RolePermission,
    SecurityPolicy,
    SupportCase,
    Tenant,
    User,
)
from app.settings import load_settings


def make_fixture(db):
    """Create a new isolated tenant; never update an existing tenant or account."""
    tag = uuid4().hex
    tenant = Tenant(slug="intentlock-execution-demo-" + tag)
    # Invalid password hashes make these non-login service demonstration identities.
    users = [
        User(login=f"execution-{tag}-{kind}@example.invalid", password_hash="!")
        for kind in ("requester", "reviewer", "dispatcher")
    ]
    db.add_all([tenant, *users])
    db.flush()
    members = [
        Membership(tenant_id=tenant.id, user_id=user.id, team="support")
        for user in users
    ]
    agent = Agent(tenant_id=tenant.id, name="synthetic-agent")
    contact = Contact(
        tenant_id=tenant.id,
        display_name="Synthetic contact",
        email="customer@example.invalid",
        verified=True,
    )
    db.add_all([*members, agent, contact])
    db.flush()
    requester, reviewer, dispatcher = members
    case = SupportCase(
        tenant_id=tenant.id,
        reference="DEMO-1",
        contact_id=contact.id,
        assigned_team="support",
        title="Synthetic case",
        public_description="Synthetic case",
    )
    policy = SecurityPolicy(
        tenant_id=tenant.id,
        author_membership_id=requester.id,
        name="Synthetic policy",
        description="Synthetic",
        revision=1,
        active=True,
        configuration={
            "allowed_tools": ["read_case", "propose_reply"],
            "require_review": True,
        },
    )
    db.add_all([case, policy])
    provision_role_definitions(db, tenant.id)
    roles = {
        r.name: r for r in db.scalars(select(Role).where(Role.tenant_id == tenant.id))
    }
    dispatch_role = Role(tenant_id=tenant.id, name="DISPATCHER")
    permission = db.scalar(
        select(Permission).where(Permission.name == "dispatch.execute")
    )
    if permission is None:
        permission = Permission(name="dispatch.execute")
        db.add(permission)
    db.add(dispatch_role)
    db.flush()
    db.add_all(
        [
            MembershipRole(
                tenant_id=tenant.id,
                membership_id=requester.id,
                role_id=roles["OPERATOR"].id,
            ),
            MembershipRole(
                tenant_id=tenant.id,
                membership_id=reviewer.id,
                role_id=roles["REVIEWER"].id,
            ),
            MembershipRole(
                tenant_id=tenant.id,
                membership_id=dispatcher.id,
                role_id=dispatch_role.id,
            ),
            RolePermission(
                tenant_id=tenant.id,
                role_id=dispatch_role.id,
                permission_id=permission.id,
            ),
        ]
    )
    for name in ("cases.read", "proposals.create"):
        scope = db.scalar(select(Permission).where(Permission.name == name))
        db.add(
            AgentScope(tenant_id=tenant.id, agent_id=agent.id, permission_id=scope.id)
        )
    db.flush()
    proposal = ActionProposal(
        tenant_id=tenant.id,
        actor_user_id=users[0].id,
        membership_id=requester.id,
        agent_id=agent.id,
        case_id=case.id,
        contact_id=contact.id,
        policy_id=policy.id,
        tool="propose_reply",
        request_key=tag,
        request_fingerprint="synthetic",
    )
    db.add(proposal)
    db.flush()
    db.add(
        ProposalSnapshot(
            tenant_id=tenant.id,
            proposal_id=proposal.id,
            tool="propose_reply",
            operation="draft_reply",
            draft="Synthetic reply",
            destination=contact.email,
            contact_version=contact.version,
            case_version=case.version,
            membership_version=requester.version,
            agent_version=agent.version,
            policy_revision=policy.revision,
        )
    )
    db.flush()
    db.add(
        ProposalReview(
            tenant_id=tenant.id,
            proposal_id=proposal.id,
            reviewer_user_id=users[1].id,
            reviewer_membership_id=reviewer.id,
            reviewer_membership_version=reviewer.version,
            proposal_version=proposal.version,
            decision="APPROVE",
            request_key=uuid4().hex,
            request_fingerprint="synthetic",
        )
    )
    db.flush()
    proposal.status = "APPROVED"
    proposal.version += 1
    db.flush()
    return tenant, users, members, contact, policy, proposal, roles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, choices=["intentlock_dev"])
    parser.add_argument(
        "--scenario",
        required=True,
        choices=["unchanged", "contact", "policy", "permission", "restore"],
    )
    args = parser.parse_args()
    load_settings()
    if os.getenv("APP_ENV", "development") != "development":
        raise SystemExit("Requires APP_ENV=development")
    try:
        with Session(get_engine(), expire_on_commit=False) as db:
            with db.begin():
                target = db.execute(
                    text(
                        "SELECT current_database(), inet_server_addr()::text, inet_server_port()"
                    )
                ).one()
                if target != (args.database, "127.0.0.1/32", 5433):
                    raise ValueError(
                        "Requires explicitly selected local intentlock_dev on port 5433"
                    )
                tenant, users, members, contact, policy, proposal, roles = make_fixture(
                    db
                )
                if args.scenario == "contact":
                    contact.email = "changed@example.invalid"
                elif args.scenario == "policy":
                    policy.active = False
                    db.flush()
                    db.add(
                        SecurityPolicy(
                            tenant_id=tenant.id,
                            author_membership_id=members[0].id,
                            name="Synthetic policy",
                            description="Synthetic",
                            revision=2,
                            active=True,
                            configuration={
                                "allowed_tools": ["read_case", "propose_reply"],
                                "require_review": True,
                            },
                        )
                    )
                elif args.scenario == "permission":
                    db.delete(
                        db.get(
                            MembershipRole,
                            (tenant.id, members[1].id, roles["REVIEWER"].id),
                        )
                    )
                identity = DispatcherIdentity(tenant.id, users[2].id, members[2].id)
                proposal_id = proposal.id
            result = revalidate_and_continue(db, identity, proposal_id, lambda *_: None)
            print(
                "Synthetic fixture created; outcome:",
                "ALLOW / REVALIDATION_OK"
                if result is None
                else f"{result.decision} / {result.reason}",
            )
            print(
                "A fresh isolated synthetic tenant was created; previous fixtures and records were preserved."
            )
    except (SQLAlchemyError, ValueError):
        print(
            "Demonstration failed. A committed synthetic fixture may remain; no unrelated records were changed.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
