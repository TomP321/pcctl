"""Argon2 password hashing and verification."""


def hash_password(password: str) -> str:
    """Hash a password with Argon2."""
    from argon2 import PasswordHasher

    return PasswordHasher().hash(password)


def verify_password(password: str, hashed: str) -> bool:
    """Check a password without revealing the hash."""
    from argon2 import PasswordHasher
    from argon2.exceptions import InvalidHashError, VerificationError

    try:
        return PasswordHasher().verify(hashed, password)
    except (InvalidHashError, VerificationError):
        return False
