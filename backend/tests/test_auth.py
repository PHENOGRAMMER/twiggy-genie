
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest

from sqlalchemy import text

from twiggy_genie.auth.tokens import hash_bearer_token


def create_eval_token(
    client,
    *,
    diet="veg",
    allergens=None,
    city="Mumbai",
    budget=500,
):
    """Create an evaluation user and return its bearer token."""

    response = client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": allergens or [],
            "city": city,
            "budget": budget,
        },
    )

    assert response.status_code == 200, response.text

    return response.json()["token"]


def signup_user(
    client,
    email="test@example.com",
    password="StrongPassword#2026",
):
    """Register a normal Twiggy Genie user."""

    return client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": password,
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Mumbai",
            "budget": 600,
        },
    )


def test_eval_token_contract_and_persistence(client, db_connection):
    """Verify the exact challenge evaluation-token contract."""

    token = create_eval_token(
        client,
        diet="veg",
        allergens=["peanut"],
        city="Mumbai",
        budget=500,
    )

    assert isinstance(token, str)
    assert len(token) >= 40

    profile_response = client.get(
        "/api/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert profile_response.status_code == 200

    profile = profile_response.json()

    assert profile["is_evaluation_user"] is True
    assert profile["email"] is None

    assert profile["profile"] == {
        "diet": "veg",
        "city": "Mumbai",
        "budget": 500,
        "allergens": ["peanut"],
    }

    user_id = UUID(profile["id"])

    row = db_connection.execute(
        text(
            """
            SELECT
                email,
                password_hash,
                is_evaluation_user
            FROM users
            WHERE id = :user_id
            """
        ),
        {"user_id": user_id},
    ).mappings().one()

    assert row["email"] is None
    assert row["password_hash"] is None
    assert row["is_evaluation_user"] is True

    token_hash = hash_bearer_token(token)

    stored_token = db_connection.execute(
        text(
            """
            SELECT token_hash, token_prefix
            FROM api_tokens
            WHERE user_id = :user_id
            """
        ),
        {"user_id": user_id},
    ).mappings().one()

    assert stored_token["token_hash"] == token_hash
    assert stored_token["token_hash"] != token


@pytest.mark.parametrize(
    "diet",
    ["veg", "jain", "eggetarian", "nonveg"],
)
def test_all_supported_diets(client, diet):
    """All four required evaluation diet values must work."""

    token = create_eval_token(
        client,
        diet=diet,
        city="Pune",
    )

    response = client.get(
        "/api/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["profile"]["diet"] == diet


def test_invalid_diet_is_rejected(client):
    response = client.post(
        "/api/eval/token",
        json={
            "diet": "vegan",
            "allergens": [],
            "city": "Mumbai",
            "budget": 500,
        },
    )

    assert response.status_code == 422


def test_unknown_allergen_is_rejected(client):
    response = client.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "allergens": ["mystery_allergen"],
            "city": "Mumbai",
            "budget": 500,
        },
    )

    assert response.status_code == 422


def test_eval_requests_create_fresh_users(client):
    first_token = create_eval_token(client)
    second_token = create_eval_token(client)

    first_profile = client.get(
        "/api/me",
        headers={"Authorization": f"Bearer {first_token}"},
    ).json()

    second_profile = client.get(
        "/api/me",
        headers={"Authorization": f"Bearer {second_token}"},
    ).json()

    assert first_profile["id"] != second_profile["id"]


def test_signup_and_login(client):
    email = "signup@example.com"
    password = "StrongPassword#2026"

    signup_response = signup_user(
        client,
        email=email,
        password=password,
    )

    assert signup_response.status_code == 201, signup_response.text

    signup_data = signup_response.json()

    assert signup_data["token"]
    assert signup_data["user"]["email"] == email
    assert signup_data["user"]["is_evaluation_user"] is False

    login_response = client.post(
        "/api/auth/login",
        json={
            "email": email,
            "password": password,
        },
    )

    assert login_response.status_code == 200
    assert login_response.json()["token"]


def test_duplicate_email_registration_is_rejected(client):
    email = "duplicate@example.com"

    first = signup_user(client, email=email)
    second = signup_user(client, email=email)

    assert first.status_code == 201
    assert second.status_code == 409


def test_invalid_login_password_is_rejected(client):
    email = "invalid-password@example.com"

    signup_response = signup_user(client, email=email)

    assert signup_response.status_code == 201

    login_response = client.post(
        "/api/auth/login",
        json={
            "email": email,
            "password": "WrongPassword#2026",
        },
    )

    assert login_response.status_code == 401


def test_normal_user_password_is_hashed(client, db_connection):
    email = "password-hash@example.com"
    password = "StrongPassword#2026"

    response = signup_user(
        client,
        email=email,
        password=password,
    )

    assert response.status_code == 201

    row = db_connection.execute(
        text(
            """
            SELECT password_hash, is_evaluation_user
            FROM users
            WHERE email = :email
            """
        ),
        {"email": email},
    ).mappings().one()

    assert row["is_evaluation_user"] is False
    assert row["password_hash"] != password
    assert row["password_hash"].startswith("$argon2id$")


def test_missing_bearer_token_is_rejected(client):
    response = client.get("/api/me")

    assert response.status_code == 401


def test_invalid_bearer_token_is_rejected(client):
    response = client.get(
        "/api/me",
        headers={
            "Authorization": "Bearer this-is-not-a-valid-token"
        },
    )

    assert response.status_code == 401


def test_expired_bearer_token_is_rejected(client, db_connection):
    token = create_eval_token(client)

    token_hash = hash_bearer_token(token)

    db_connection.execute(
        text(
            """
            UPDATE api_tokens
            SET expires_at = :expires_at
            WHERE token_hash = :token_hash
            """
        ),
        {
            "expires_at": datetime.now(timezone.utc) - timedelta(minutes=1),
            "token_hash": token_hash,
        },
    )

    response = client.get(
        "/api/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


def test_revoked_bearer_token_is_rejected(client):
    token = create_eval_token(client)

    headers = {
        "Authorization": f"Bearer {token}"
    }

    logout_response = client.post(
        "/api/auth/logout",
        headers=headers,
    )

    assert logout_response.status_code == 204

    profile_response = client.get(
        "/api/me",
        headers=headers,
    )

    assert profile_response.status_code == 401


def test_profile_update(client):
    token = create_eval_token(
        client,
        diet="veg",
        allergens=["peanut"],
    )

    headers = {
        "Authorization": f"Bearer {token}"
    }

    response = client.patch(
        "/api/me/profile",
        headers=headers,
        json={
            "diet": "jain",
            "allergens": ["tree_nut"],
            "city": "Pune",
            "budget": 750,
        },
    )

    assert response.status_code == 200, response.text

    profile = response.json()["profile"]

    assert profile["diet"] == "jain"
    assert profile["allergens"] == ["tree_nut"]
    assert profile["city"] == "Pune"
    assert profile["budget"] == 750


def test_address_access_is_user_isolated(client):
    token_a = create_eval_token(client, city="Mumbai")
    token_b = create_eval_token(client, city="Pune")

    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    address_response = client.post(
        "/api/me/addresses",
        headers=headers_a,
        json={
            "label": "Home",
            "address_line": "123 Test Street, Andheri",
            "city": "Mumbai",
            "state": "Maharashtra",
            "postal_code": "400053",
            "latitude": 19.1197,
            "longitude": 72.8464,
        },
    )

    assert address_response.status_code == 201

    address_id = address_response.json()["id"]

    # User B must not be able to modify User A's address.
    unauthorized_response = client.patch(
        f"/api/me/addresses/{address_id}/default",
        headers=headers_b,
    )

    assert unauthorized_response.status_code == 404

    # The actual owner can still access their own address.
    owner_response = client.patch(
        f"/api/me/addresses/{address_id}/default",
        headers=headers_a,
    )

    assert owner_response.status_code == 200


def test_user_cannot_read_another_users_profile(client):
    token_a = create_eval_token(client, city="Mumbai")
    token_b = create_eval_token(client, city="Pune")

    profile_a = client.get(
        "/api/me",
        headers={"Authorization": f"Bearer {token_a}"},
    ).json()

    profile_b = client.get(
        "/api/me",
        headers={"Authorization": f"Bearer {token_b}"},
    ).json()

    assert profile_a["id"] != profile_b["id"]

    # Supplying another user's ID as a query parameter
    # must not change the authenticated identity.
    response = client.get(
        f"/api/me?user_id={profile_b['id']}",
        headers={"Authorization": f"Bearer {token_a}"},
    )

    assert response.status_code == 200
    assert response.json()["id"] == profile_a["id"]
