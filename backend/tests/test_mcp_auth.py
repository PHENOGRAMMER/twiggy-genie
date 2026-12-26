import asyncio
from datetime import datetime, timedelta, timezone

from twiggy_genie.auth.tokens import hash_bearer_token
from twiggy_genie.models import ApiToken, User, UserProfile
from twiggy_genie.mcp.auth import resolve_mcp_principal
from twiggy_genie.mcp.server import mcp_server


def create_token_record(
    db_session,
    *,
    raw_token="test-twiggy-token-123456789",
    active=True,
    revoked=False,
    expired=False,
):
    now = datetime.now(timezone.utc)

    user = User(
        is_evaluation_user=True,
        is_active=active,
    )

    user.profile = UserProfile(
        diet="veg",
        city="Mumbai",
        default_budget_paise=50000,
    )

    token = ApiToken(
        token_hash=hash_bearer_token(raw_token),
        token_prefix=raw_token[:12],
        expires_at=(
            now - timedelta(minutes=1)
            if expired
            else now + timedelta(hours=1)
        ),
        revoked_at=now if revoked else None,
    )

    user.api_tokens.append(token)

    db_session.add(user)
    db_session.flush()

    return user, token, raw_token


def test_valid_token_resolves_correct_user(db_session):
    user, token, raw_token = create_token_record(db_session)

    principal = resolve_mcp_principal(
        db_session,
        raw_token,
    )

    assert principal is not None
    assert principal.user_id == user.id
    assert principal.token_id == token.id


def test_invalid_token_is_rejected(db_session):
    principal = resolve_mcp_principal(
        db_session,
        "unknown-token",
    )

    assert principal is None


def test_expired_token_is_rejected(db_session):
    _, _, raw_token = create_token_record(
        db_session,
        expired=True,
    )

    principal = resolve_mcp_principal(
        db_session,
        raw_token,
    )

    assert principal is None


def test_revoked_token_is_rejected(db_session):
    _, _, raw_token = create_token_record(
        db_session,
        revoked=True,
    )

    principal = resolve_mcp_principal(
        db_session,
        raw_token,
    )

    assert principal is None


def test_inactive_user_token_is_rejected(db_session):
    _, _, raw_token = create_token_record(
        db_session,
        active=False,
    )

    principal = resolve_mcp_principal(
        db_session,
        raw_token,
    )

    assert principal is None


def test_mcp_endpoint_requires_bearer_token(client):
    response = client.post("/mcp")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_mcp_endpoint_rejects_invalid_bearer_token(client):
    response = client.post(
        "/mcp",
        headers={
            "Authorization": "Bearer invalid-twiggy-token",
        },
    )

    assert response.status_code == 401


def test_mcp_registers_exactly_eight_required_tools():
    tools = asyncio.run(mcp_server.list_tools())

    actual_names = {
        tool.name
        for tool in tools
    }

    expected_names = {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }

    assert actual_names == expected_names