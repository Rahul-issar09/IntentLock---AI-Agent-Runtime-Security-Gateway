"""Argon2id password hashes; callers must never log input or encoded hashes."""

import os
import secrets

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.settings import load_settings

load_settings()


def password_hasher() -> PasswordHasher:
    memory = int(os.getenv("ARGON2_MEMORY_KIB", "19456"))
    iterations = int(os.getenv("ARGON2_ITERATIONS", "2"))
    parallelism = int(os.getenv("ARGON2_PARALLELISM", "1"))
    if memory < 19456 or iterations < 2 or parallelism < 1:
        raise ValueError("Argon2 parameters are below the configured minimum")
    return PasswordHasher(
        time_cost=iterations, memory_cost=memory, parallelism=parallelism, type=Type.ID
    )


# Fixed for the life of this process, random across restarts, never an account credential.
_dummy_hash = password_hasher().hash(secrets.token_urlsafe(32))


def hash_password(password: str) -> str:
    return password_hasher().hash(password)


def verify_password(encoded: str | None, password: str) -> bool:
    hasher = password_hasher()
    try:
        result = hasher.verify(
            encoded if encoded is not None else _dummy_hash, password
        )
        return bool(result) and encoded is not None
    except VerifyMismatchError:
        return False
    except (VerificationError, InvalidHashError):
        # A malformed stored hash also receives a dummy verification.
        if encoded is not None:
            try:
                hasher.verify(_dummy_hash, password)
            except VerificationError:
                pass
        return False


def needs_rehash(encoded: str) -> bool:
    return password_hasher().check_needs_rehash(encoded)
