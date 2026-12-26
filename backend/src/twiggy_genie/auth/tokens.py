
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from uuid import UUID

from sqlalchemy.orm import Session

from twiggy_genie.models import ApiToken


TOKEN_LIFETIME = timedelta(hours=24)


@dataclass(frozen=True)
class IssuedToken:
    token: str
    expires_at: datetime


def hash_bearer_token(token: str) -> str:
    """Return the SHA-256 digest of a bearer token."""

    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def issue_bearer_token(
    db: Session,
    user_id: UUID,
    lifetime: timedelta = TOKEN_LIFETIME,
) -> IssuedToken:
    """Create a secure bearer token and persist only its hash."""

    if lifetime.total_seconds() <= 0:
        raise ValueError("Token lifetime must be positive.")

    raw_token = secrets.token_urlsafe(32)

    now = datetime.now(timezone.utc)
    expires_at = now + lifetime

    token_record = ApiToken(
        user_id=user_id,
        token_hash=hash_bearer_token(raw_token),
        token_prefix=raw_token[:8],
        expires_at=expires_at,
    )

    db.add(token_record)

    return IssuedToken(
        token=raw_token,
        expires_at=expires_at,
    )
    