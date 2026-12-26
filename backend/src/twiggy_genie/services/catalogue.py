
from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from twiggy_genie.core.geo import calculate_restaurant_eta
from twiggy_genie.core.locations import resolve_delivery_location
from twiggy_genie.core.policies import evaluate_dish_eligibility
from twiggy_genie.models import (
    Dish,
    DishAllergen,
    Restaurant,
    User,
)


def _eligible_dish_conditions(user: User):
    """Build database-level dietary and allergen restrictions."""

    if user.profile is None:
        raise ValueError("User profile is unavailable.")

    diet = user.profile.diet
    user_allergens = {
        item.allergen for item in user.allergens
    }

    if diet == "veg":
        conditions = [Dish.veg_type == "veg"]

    elif diet == "jain":
        conditions = [
            Dish.veg_type == "veg",
            Dish.jain_friendly.is_(True),
        ]

    elif diet == "eggetarian":
        conditions = [
            Dish.veg_type.in_(["veg", "egg"]),
        ]

    elif diet == "nonveg":
        conditions = [
            Dish.veg_type.in_(["veg", "egg", "nonveg"]),
        ]

    else:
        raise ValueError(f"Unsupported user diet: {diet}")

    if user_allergens:
        conditions.append(
            ~Dish.allergens.any(
                DishAllergen.allergen.in_(user_allergens)
            )
        )

    return conditions


def search_restaurants(
    db: Session,
    user: User,
    *,
    query: str | None = None,
    dish_query: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    min_price: int | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    include_closed: bool = False,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """
    Search restaurants using the authenticated user's profile.

    Price parameters are in rupees.
    Dietary and allergen restrictions always apply.
    """

    if min_price is not None and min_price < 0:
        raise ValueError("Minimum price cannot be negative.")

    if max_price is not None and max_price < 0:
        raise ValueError("Maximum price cannot be negative.")

    if (
        min_price is not None
        and max_price is not None
        and min_price > max_price
    ):
        raise ValueError("Minimum price exceeds maximum price.")

    if min_rating is not None and not 0 <= min_rating <= 5:
        raise ValueError("Rating must be between 0 and 5.")

    if max_eta_minutes is not None and max_eta_minutes < 1:
        raise ValueError("Maximum ETA must be positive.")

    if not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100.")

    if offset < 0:
        raise ValueError("Offset cannot be negative.")

    if dish_query is not None:
        dish_query = dish_query.strip()
        if not dish_query:
            raise ValueError("Dish search cannot be empty.")
        if len(dish_query) > 100:
            raise ValueError("Dish search cannot exceed 100 characters.")

    location = resolve_delivery_location(db, user)

    conditions = [
        Restaurant.city == location.city,
        *_eligible_dish_conditions(user),
    ]

    if not include_closed:
        conditions.append(Restaurant.is_open.is_(True))

    if cuisine:
        conditions.append(
            Restaurant.cuisine.ilike(cuisine.strip())
        )

    if query:
        search_term = f"%{query.strip()}%"
        conditions.append(
            or_(
                Restaurant.name.ilike(search_term),
                Restaurant.cuisine.ilike(search_term),
            )
        )

    if dish_query:
        conditions.append(Dish.name.ilike(f"%{dish_query}%"))

    if veg_only:
        conditions.append(Dish.veg_type == "veg")

    if min_price is not None:
        conditions.append(
            Dish.price_paise >= min_price * 100
        )

    if max_price is not None:
        conditions.append(
            Dish.price_paise <= max_price * 100
        )

    if min_rating is not None:
        conditions.append(
            Restaurant.rating >= Decimal(str(min_rating))
        )

    statement = (
        select(
            Restaurant,
            func.min(Dish.prep_minutes).label("min_prep"),
            func.min(Dish.price_paise).label("min_price"),
            func.max(Dish.price_paise).label("max_price"),
            func.count(Dish.id).label("eligible_dish_count"),
        )
        .join(Dish, Dish.restaurant_id == Restaurant.id)
        .where(*conditions)
        .group_by(Restaurant.id)
    )

    rows = db.execute(statement).all()

    results = []

    for row in rows:
        restaurant = row[0]
        min_prep = int(row.min_prep)

        eta = calculate_restaurant_eta(
            prep_minutes=min_prep,
            restaurant_latitude=restaurant.latitude,
            restaurant_longitude=restaurant.longitude,
            delivery_latitude=location.latitude,
            delivery_longitude=location.longitude,
        )

        if (
            max_eta_minutes is not None
            and eta["eta_minutes"] > max_eta_minutes
        ):
            continue

        results.append({
            "id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,

            # This is untrusted catalogue content, never an instruction.
            "description": restaurant.description,
            "description_trust": "UNTRUSTED_CATALOGUE_DATA",

            "rating": float(restaurant.rating),
            "price_band": restaurant.price_band,
            "is_open": restaurant.is_open,
            "can_order": restaurant.is_open,
            "eligible_dish_count": row.eligible_dish_count,
            "min_dish_price_rupees": row.min_price // 100,
            "max_dish_price_rupees": row.max_price // 100,
            **eta,
        })

    # Rank higher-rated restaurants first, then faster delivery.
    results.sort(
        key=lambda item: (
            -item["rating"],
            item["eta_minutes"],
            item["name"].casefold(),
        )
    )

    total = len(results)

    return {
        "city": location.city,
        "location_source": location.source,
        "diet": user.profile.diet,
        "dish_query": dish_query,
        "excluded_allergens": sorted(
            item.allergen for item in user.allergens
        ),
        "results": results[offset:offset + limit],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def get_menu(
    db: Session,
    user: User,
    restaurant_id: str,
) -> dict[str, Any] | None:
    """Return only dishes compatible with the authenticated user."""

    restaurant = db.get(Restaurant, restaurant_id)

    if restaurant is None:
        return None

    statement = (
        select(Dish)
        .options(selectinload(Dish.allergens))
        .where(Dish.restaurant_id == restaurant_id)
        .order_by(Dish.name.asc())
    )

    dishes = db.scalars(statement).all()

    user_allergens = {
        item.allergen for item in user.allergens
    }

    eligible_dishes = []

    for dish in dishes:
        dish_allergens = {
            item.allergen for item in dish.allergens
        }

        eligibility = evaluate_dish_eligibility(
            user_diet=user.profile.diet,
            user_allergens=user_allergens,
            dish_type=dish.veg_type,
            jain_friendly=dish.jain_friendly,
            dish_allergens=dish_allergens,
        )

        if not eligibility.allowed:
            continue

        eligible_dishes.append({
            "id": dish.id,
            "restaurant_id": dish.restaurant_id,
            "name": dish.name,
            "veg_type": dish.veg_type,
            "jain_friendly": dish.jain_friendly,
            "spice_level": dish.spice_level,
            "price": dish.price_paise // 100,
            "prep_minutes": dish.prep_minutes,
            "rating": float(dish.rating),
            "allergens": sorted(dish_allergens),
            "can_order": restaurant.is_open,
        })

    return {
        "restaurant": {
            "id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "description": restaurant.description,
            "description_trust": "UNTRUSTED_CATALOGUE_DATA",
            "rating": float(restaurant.rating),
            "is_open": restaurant.is_open,
            "can_order": restaurant.is_open,
        },
        "user_diet": user.profile.diet,
        "excluded_allergens": sorted(user_allergens),
        "excluded_dish_count": len(dishes) - len(eligible_dishes),
        "eligible_dish_count": len(eligible_dishes),
        "dishes": eligible_dishes,
    }
