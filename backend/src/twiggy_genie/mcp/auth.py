from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

import anyio
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from twiggy_genie.auth.tokens import hash_bearer_token
from twiggy_genie.db.session import SessionLocal
from twiggy_genie.models import ApiToken


@dataclass(frozen=True)
class MCPPrincipal:
    """Authenticated Twiggy identity for one MCP request."""

    user_id: UUID
    token_id: UUID


current_mcp_principal: ContextVar[MCPPrincipal | None] = (
    ContextVar("current_mcp_principal", default=None)
)


def resolve_mcp_principal(
    db: Session,
    bearer_token: str,
) -> MCPPrincipal | None:
    """
    Validate an opaque Twiggy bearer token.

    The raw token is never stored in the database.
    """

    if (
        not isinstance(bearer_token, str)
        or not bearer_token
        or len(bearer_token) > 4096
    ):
        return None

    token_hash = hash_bearer_token(bearer_token)

    token_record = db.scalar(
        select(ApiToken)
        .options(joinedload(ApiToken.user))
        .where(ApiToken.token_hash == token_hash)
    )

    if token_record is None:
        return None

    now = datetime.now(timezone.utc)

    if token_record.revoked_at is not None:
        return None

    if token_record.expires_at <= now:
        return None

    if not token_record.user.is_active:
        return None

    return MCPPrincipal(
        user_id=token_record.user_id,
        token_id=token_record.id,
    )


def _resolve_using_database(
    bearer_token: str,
) -> MCPPrincipal | None:
    """Resolve a token using a short-lived database session."""

    with SessionLocal() as db:
        return resolve_mcp_principal(db, bearer_token)


def get_current_mcp_principal() -> MCPPrincipal:
    """Return the identity associated with the current MCP request."""

    principal = current_mcp_principal.get()

    if principal is None:
        raise RuntimeError(
            "No authenticated Twiggy identity is available."
        )

    return principal


class MCPBearerAuthMiddleware:
    """
    Authenticate every request addressed to the MCP endpoint.

    This middleware deliberately does not implement OAuth discovery.
    It validates Twiggy's existing opaque bearer tokens.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:

        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")

        if not (
            path == "/mcp"
            or path.startswith("/mcp/")
        ):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        authorization = headers.get("authorization", "")

        scheme, separator, bearer_token = authorization.partition(" ")

        if (
            not separator
            or scheme.lower() != "bearer"
            or not bearer_token.strip()
        ):
            await self._unauthorized(scope, receive, send)
            return

        try:
            principal = await anyio.to_thread.run_sync(
                _resolve_using_database,
                bearer_token.strip(),
            )
        except Exception:
            # Do not convert database failures into invalid-token
            # responses or expose internal database information.
            raise

        if principal is None:
            await self._unauthorized(scope, receive, send)
            return

        context_token = current_mcp_principal.set(principal)

        try:
            await self.app(scope, receive, send)
        finally:
            current_mcp_principal.reset(context_token)

    @staticmethod
    async def _unauthorized(
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:

        response = JSONResponse(
            status_code=401,
            content={
                "detail": "Invalid or expired authentication token."
            },
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )

        await response(scope, receive, send)