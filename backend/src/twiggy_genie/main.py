import sys
from pathlib import Path

_SRC_DIR = str(Path(__file__).resolve().parents[1])
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from twiggy_genie.api.agent import router as agent_router
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from twiggy_genie.api.auth import router as auth_router
from twiggy_genie.api.catalogue import router as catalogue_router
from twiggy_genie.api.commerce import router as commerce_router
from twiggy_genie.api.users import router as users_router
from twiggy_genie.mcp.auth import MCPBearerAuthMiddleware
from twiggy_genie.mcp.server import (
    mcp_http_app,
    mcp_server,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage MCP session-manager startup and shutdown."""

    async with mcp_server.session_manager.run():
        yield


app = FastAPI(
    title="Twiggy Genie API",
    description=(
        "Secure food commerce backend and "
        "MCP-powered AI food ordering platform."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


# Existing REST API routes.
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(catalogue_router)
app.include_router(commerce_router)
app.include_router(agent_router)


@app.get("/health", tags=["Health"])
def health_check():
    return {
        "status": "healthy",
        "service": "twiggy-genie",
    }


# Protect the mounted MCP transport with Twiggy bearer authentication.
app.add_middleware(MCPBearerAuthMiddleware)


# Keep this last: the root mount must not shadow existing REST routes.
app.mount("/", mcp_http_app)