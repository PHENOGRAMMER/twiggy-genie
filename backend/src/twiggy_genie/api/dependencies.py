
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from twiggy_genie.db.session import get_db
from twiggy_genie.models import ApiToken, User
from twiggy_genie.auth.tokens import hash_bearer_token


bearer_scheme = HTTPBearer(auto_error=False)


def get_current_token(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> ApiToken:

    unauthorized = HTTPException(
        status_code=401,
        detail="Invalid or expired authentication token.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized

    token_hash = hash_bearer_token(credentials.credentials)

    token_record = db.scalar(
        select(ApiToken)
        .options(joinedload(ApiToken.user))
        .where(ApiToken.token_hash == token_hash)
    )

    if token_record is None:
        raise unauthorized

    now = datetime.now(timezone.utc)

    if token_record.revoked_at is not None:
        raise unauthorized

    if token_record.expires_at <= now:
        raise unauthorized

    if not token_record.user.is_active:
        raise unauthorized

    return token_record


def get_current_user(
    token: Annotated[ApiToken, Depends(get_current_token)],
) -> User:

    return token.user
