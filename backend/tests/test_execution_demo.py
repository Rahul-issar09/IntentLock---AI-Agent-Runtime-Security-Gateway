"""The development fixture factory is exercised only in the test database."""

import pytest

from app.execution_revalidation import DispatcherIdentity, revalidate_and_continue
from scripts.execution_demo import make_fixture
import test_security_foundation as security

db_fixture = pytest.fixture(name="db")(security.db.__wrapped__)


def test_synthetic_fixture_creates_valid_isolated_approval(db):
    tenant, users, members, _, _, proposal, _ = make_fixture(db)
    identity = DispatcherIdentity(tenant.id, users[2].id, members[2].id)
    proposal_id = proposal.id
    assert all(user.password_hash == "!" for user in users)
    db.commit()
    assert revalidate_and_continue(db, identity, proposal_id, lambda *_: None) is None
