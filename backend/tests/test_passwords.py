from app.passwords import hash_password, needs_rehash, verify_password


def test_argon2id_hashes_use_unique_salts_and_verify():
    first = hash_password("synthetic test password")
    second = hash_password("synthetic test password")
    assert first.startswith("$argon2id$") and first != second
    assert verify_password(first, "synthetic test password")
    assert not verify_password(first, "wrong synthetic password")
    assert not verify_password(None, "synthetic test password")
    assert not verify_password("invalid", "synthetic test password")
    assert not needs_rehash(first)


def test_password_hash_parameters_can_be_rehashed():
    from argon2 import PasswordHasher, Type

    old = PasswordHasher(
        time_cost=3, memory_cost=19456, parallelism=1, type=Type.ID
    ).hash("synthetic password")
    assert verify_password(old, "synthetic password")
    assert needs_rehash(old)
    assert not needs_rehash(hash_password("synthetic password"))
