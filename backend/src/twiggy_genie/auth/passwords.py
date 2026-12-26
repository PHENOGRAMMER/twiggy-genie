
from pwdlib import PasswordHash


# Argon2id is selected by pwdlib's recommended configuration.
password_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """Hash a password before storing it."""

    if not password:
        raise ValueError("Password cannot be empty.")

    return password_hasher.hash(password)


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against its stored Argon2 hash."""

    if not password or not stored_hash:
        return False

    try:
        return password_hasher.verify(password, stored_hash)
    except (ValueError, TypeError):
        return False
