
from sqlalchemy import select

from twiggy_genie.models import Dish, Restaurant


def create_token(
    client,
    *,
    diet="veg",
    allergens=None,
    city="Mumbai",
    budget=500,
):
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


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_restaurant_search_returns_open_restaurants(client):
    token = create_token(client)

    response = client.get(
        "/api/restaurants",
        headers=auth_headers(token),
    )

    assert response.status_code == 200

    data = response.json()

    assert data["city"] == "Mumbai"
    assert data["total"] > 0

    for restaurant in data["results"]:
        assert restaurant["city"] == "Mumbai"
        assert restaurant["is_open"] is True
        assert restaurant["can_order"] is True
        assert restaurant["eligible_dish_count"] > 0


def test_restaurant_search_obeys_city_profile(client):
    token = create_token(
        client,
        diet="nonveg",
        city="Pune",
    )

    response = client.get(
        "/api/restaurants",
        headers=auth_headers(token),
    )

    assert response.status_code == 200

    assert all(
        restaurant["city"] == "Pune"
        for restaurant in response.json()["results"]
    )


def test_restaurant_search_respects_max_price(client):
    token = create_token(
        client,
        diet="nonveg",
        city="Mumbai",
    )

    response = client.get(
        "/api/restaurants",
        params={"max_price": 300},
        headers=auth_headers(token),
    )

    assert response.status_code == 200

    for restaurant in response.json()["results"]:
        assert restaurant["max_dish_price_rupees"] <= 300


def test_restaurant_search_respects_max_eta(client):
    token = create_token(client)

    response = client.get(
        "/api/restaurants",
        params={"max_eta_minutes": 1},
        headers=auth_headers(token),
    )

    assert response.status_code == 200
    assert response.json()["results"] == []


def test_restaurant_search_rejects_invalid_price_range(client):
    token = create_token(client)

    response = client.get(
        "/api/restaurants",
        params={
            "min_price": 500,
            "max_price": 200,
        },
        headers=auth_headers(token),
    )

    assert response.status_code == 422


def test_restaurant_search_requires_authentication(client):
    response = client.get("/api/restaurants")

    assert response.status_code == 401


def test_menu_excludes_user_allergens(client):
    token = create_token(
        client,
        diet="veg",
        allergens=["peanut"],
    )

    response = client.get(
        "/api/restaurants/R001/menu",
        headers=auth_headers(token),
    )

    assert response.status_code == 200

    data = response.json()

    assert data["restaurant"]["id"] == "R001"

    for dish in data["dishes"]:
        assert dish["veg_type"] == "veg"
        assert "peanut" not in dish["allergens"]


def test_menu_enforces_jain_compatibility(client):
    token = create_token(
        client,
        diet="jain",
    )

    response = client.get(
        "/api/restaurants/R001/menu",
        headers=auth_headers(token),
    )

    assert response.status_code == 200

    for dish in response.json()["dishes"]:
        assert dish["veg_type"] == "veg"
        assert dish["jain_friendly"] is True


def test_menu_enforces_eggetarian_compatibility(client):
    token = create_token(
        client,
        diet="eggetarian",
    )

    response = client.get(
        "/api/restaurants/R001/menu",
        headers=auth_headers(token),
    )

    assert response.status_code == 200

    for dish in response.json()["dishes"]:
        assert dish["veg_type"] in {"veg", "egg"}


def test_menu_rejects_unknown_restaurant(client):
    token = create_token(client)

    response = client.get(
        "/api/restaurants/UNKNOWN/menu",
        headers=auth_headers(token),
    )

    assert response.status_code == 404


def test_closed_restaurant_menu_is_not_orderable(
    client,
    db_connection,
):
    token = create_token(client)

    closed_id = db_connection.scalar(
        select(Restaurant.id)
        .where(Restaurant.is_open.is_(False))
        .order_by(Restaurant.id)
        .limit(1)
    )

    assert closed_id is not None

    response = client.get(
        f"/api/restaurants/{closed_id}/menu",
        headers=auth_headers(token),
    )

    assert response.status_code == 200

    restaurant = response.json()["restaurant"]

    assert restaurant["is_open"] is False
    assert restaurant["can_order"] is False


def test_eta_breakdown_is_consistent(client):
    token = create_token(client)

    response = client.get(
        "/api/restaurants",
        headers=auth_headers(token),
    )

    assert response.status_code == 200

    for restaurant in response.json()["results"]:
        assert (
            restaurant["eta_minutes"]
            == restaurant["prep_minutes"]
            + restaurant["travel_minutes"]
        )


def test_search_results_are_paginated(client):
    token = create_token(
        client,
        diet="nonveg",
    )

    response = client.get(
        "/api/restaurants",
        params={"limit": 2, "offset": 0},
        headers=auth_headers(token),
    )

    assert response.status_code == 200

    assert len(response.json()["results"]) <= 2
    assert response.json()["limit"] == 2
    assert response.json()["offset"] == 0


def test_restaurant_search_filters_by_dish_query(client, db_connection):
    candidate = db_connection.execute(
        select(Restaurant.city, Dish.name, Dish.price_paise)
        .join(Dish, Dish.restaurant_id == Restaurant.id)
        .where(
            Restaurant.is_open.is_(True),
            Dish.veg_type == "veg",
        )
        .order_by(Restaurant.city, Dish.name)
        .limit(1)
    ).first()

    assert candidate is not None
    city, dish_name, price_paise = candidate
    max_price = (price_paise + 99) // 100

    token = create_token(client, diet="veg", city=city)

    response = client.get(
        "/api/restaurants",
        params={"dish_query": dish_name, "max_price": max_price},
        headers=auth_headers(token),
    )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["dish_query"] == dish_name
    assert data["total"] > 0

    for restaurant in data["results"]:
        menu = client.get(
            f"/api/restaurants/{restaurant['id']}/menu",
            headers=auth_headers(token),
        )
        assert menu.status_code == 200

        matching = [
            dish for dish in menu.json()["dishes"]
            if dish_name.casefold() in dish["name"].casefold()
            and dish["price"] <= max_price
        ]
        assert matching


def test_restaurant_search_unknown_dish_returns_empty(client):
    token = create_token(client)
    response = client.get(
        "/api/restaurants",
        params={"dish_query": "zzznomatchdish987654"},
        headers=auth_headers(token),
    )

    assert response.status_code == 200
    assert response.json()["total"] == 0
    assert response.json()["results"] == []


def test_restaurant_search_rejects_blank_dish_query(client):
    token = create_token(client)
    response = client.get(
        "/api/restaurants",
        params={"dish_query": "   "},
        headers=auth_headers(token),
    )

    assert response.status_code == 422

