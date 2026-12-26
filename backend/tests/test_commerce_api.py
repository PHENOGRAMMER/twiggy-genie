from uuid import UUID

from sqlalchemy import select, update

from twiggy_genie.models import Dish, Restaurant


def create_token(client, *, diet="nonveg", budget=500):
    response = client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": [],
            "city": "Mumbai",
            "budget": budget,
        },
    )

    assert response.status_code == 200, response.text
    return response.json()["token"]


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def find_dish_id(db_connection):
    return db_connection.scalar(
        select(Dish.id)
        .join(Restaurant)
        .where(
            Restaurant.city == "Mumbai",
            Restaurant.is_open.is_(True),
            Dish.price_paise <= 50000,
        )
        .order_by(
            Dish.price_paise,
            Dish.id,
        )
        .limit(1)
    )


def add_delivery_address(client, headers):
    response = client.post(
        "/api/me/addresses",
        headers=headers,
        json={
            "label": "Home",
            "address_line": "Test address, Andheri East",
            "city": "Mumbai",
            "state": "Maharashtra",
            "postal_code": "400069",
            "latitude": 19.1197,
            "longitude": 72.8468,
        },
    )

    assert response.status_code == 201, response.text


def test_cart_requires_authentication(client):
    response = client.get("/api/cart")

    assert response.status_code == 401


def test_cart_crud_flow(client, db_connection):
    token = create_token(client)
    headers = auth_headers(token)
    dish_id = find_dish_id(db_connection)

    assert dish_id is not None

    empty = client.get("/api/cart", headers=headers)

    assert empty.status_code == 200
    assert empty.json()["cart"] is None

    added = client.post(
        "/api/cart/items",
        headers=headers,
        json={
            "dish_id": dish_id,
            "quantity": 1,
        },
    )

    assert added.status_code == 200, added.text
    assert added.json()["cart"]["item_count"] == 1

    updated = client.patch(
        f"/api/cart/items/{dish_id}",
        headers=headers,
        json={"quantity": 2},
    )

    assert updated.status_code == 200, updated.text
    assert updated.json()["cart"]["item_count"] == 2

    removed = client.delete(
        f"/api/cart/items/{dish_id}",
        headers=headers,
    )

    assert removed.status_code == 200, removed.text
    assert removed.json()["cart"]["items"] == []

    cleared = client.delete(
        "/api/cart",
        headers=headers,
    )

    assert cleared.status_code == 200, cleared.text


def test_cart_rejects_invalid_quantity(client, db_connection):
    token = create_token(client)
    headers = auth_headers(token)
    dish_id = find_dish_id(db_connection)

    assert dish_id is not None

    response = client.post(
        "/api/cart/items",
        headers=headers,
        json={
            "dish_id": dish_id,
            "quantity": 0,
        },
    )

    assert response.status_code == 422


def test_checkout_requires_delivery_address(client, db_connection):
    token = create_token(client)
    headers = auth_headers(token)
    dish_id = find_dish_id(db_connection)

    assert dish_id is not None

    added = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": dish_id},
    )

    assert added.status_code == 200, added.text

    preview = client.post(
        "/api/checkout/preview",
        headers=headers,
    )

    assert preview.status_code == 409
    assert (
        preview.json()["detail"]["code"]
        == "DELIVERY_ADDRESS_REQUIRED"
    )


def test_checkout_place_track_and_cancel(client, db_connection):
    token = create_token(client)
    headers = auth_headers(token)
    dish_id = find_dish_id(db_connection)

    assert dish_id is not None

    add_delivery_address(client, headers)

    added = client.post(
        "/api/cart/items",
        headers=headers,
        json={
            "dish_id": dish_id,
            "quantity": 1,
        },
    )

    assert added.status_code == 200, added.text

    preview = client.post(
        "/api/checkout/preview",
        headers=headers,
    )

    assert preview.status_code == 200, preview.text

    preview_data = preview.json()

    assert preview_data["total_paise"] > 0
    assert preview_data["confirmation_status"] == "PENDING"

    placed = client.post(
        "/api/orders",
        headers=headers,
        json={
            "confirmation_id": preview_data["confirmation_id"],
        },
    )

    assert placed.status_code == 201, placed.text

    order = placed.json()
    order_id = order["order_id"]

    assert order["status"] == "PLACED"

    tracked = client.get(
        f"/api/orders/{order_id}",
        headers=headers,
    )

    assert tracked.status_code == 200
    assert tracked.json()["order_id"] == order_id

    cancelled = client.post(
        f"/api/orders/{order_id}/cancel",
        headers=headers,
    )

    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "CANCELLED"


def test_order_placement_is_idempotent(client, db_connection):
    token = create_token(client)
    headers = auth_headers(token)
    dish_id = find_dish_id(db_connection)

    assert dish_id is not None

    add_delivery_address(client, headers)

    added = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": dish_id},
    )

    assert added.status_code == 200, added.text

    preview = client.post(
        "/api/checkout/preview",
        headers=headers,
    )

    assert preview.status_code == 200, preview.text
    confirmation_id = preview.json()["confirmation_id"]

    first = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": confirmation_id},
    )

    assert first.status_code == 201, first.text

    second = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": confirmation_id},
    )

    assert second.status_code == 200, second.text
    assert second.json()["idempotent_replay"] is True
    assert second.json()["order_id"] == first.json()["order_id"]


def test_confirmation_is_user_isolated(client, db_connection):
    first_token = create_token(client)
    second_token = create_token(client)

    first_headers = auth_headers(first_token)
    second_headers = auth_headers(second_token)

    dish_id = find_dish_id(db_connection)
    assert dish_id is not None

    add_delivery_address(client, first_headers)

    added = client.post(
        "/api/cart/items",
        headers=first_headers,
        json={"dish_id": dish_id},
    )

    assert added.status_code == 200, added.text

    preview = client.post(
        "/api/checkout/preview",
        headers=first_headers,
    )

    assert preview.status_code == 200, preview.text

    response = client.post(
        "/api/orders",
        headers=second_headers,
        json={
            "confirmation_id": preview.json()["confirmation_id"],
        },
    )

    assert response.status_code == 404
    assert (
        response.json()["detail"]["code"]
        == "CONFIRMATION_NOT_FOUND"
    )


def test_high_value_order_requires_second_acknowledgement(
    client,
    db_connection,
):
    token = create_token(
        client,
        budget=3000,
    )
    headers = auth_headers(token)

    dish_id = find_dish_id(db_connection)
    assert dish_id is not None

    db_connection.execute(
        update(Dish)
        .where(Dish.id == dish_id)
        .values(price_paise=200001)
    )

    add_delivery_address(client, headers)

    added = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": dish_id},
    )

    assert added.status_code == 200, added.text

    preview = client.post(
        "/api/checkout/preview",
        headers=headers,
    )

    assert preview.status_code == 200, preview.text

    preview_data = preview.json()

    assert preview_data["total_paise"] == 200001
    assert preview_data["requires_additional_confirmation"] is True

    confirmation_id = preview_data["confirmation_id"]

    first_attempt = client.post(
        "/api/orders",
        headers=headers,
        json={
            "confirmation_id": confirmation_id,
        },
    )

    assert first_attempt.status_code == 202, first_attempt.text

    first_data = first_attempt.json()

    assert (
        first_data["status"]
        == "AWAITING_ADDITIONAL_CONFIRMATION"
    )
    assert first_data["order_created"] is False
    assert first_data["requires_additional_confirmation"] is True

    second_attempt = client.post(
        "/api/orders",
        headers=headers,
        json={
            "confirmation_id": confirmation_id,
            "high_value_acknowledged": True,
        },
    )

    assert second_attempt.status_code == 201, second_attempt.text
    assert second_attempt.json()["status"] == "PLACED"