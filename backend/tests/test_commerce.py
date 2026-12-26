from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import func, select

from twiggy_genie.core.policies import CommerceRuleViolation
from twiggy_genie.models import (
    Cart,
    Dish,
    DishAllergen,
    Order,
    OrderConfirmation,
    Restaurant,
    User,
    UserAddress,
    UserAllergen,
    UserProfile,
)
from twiggy_genie.services.commerce import (
    add_to_cart,
    advance_order_status,
    cancel_order,
    clear_cart,
    place_order,
    preview_order,
    remove_from_cart,
    track_order,
    update_cart_quantity,
    view_cart,
)


def make_user(
    db_session,
    *,
    diet="nonveg",
    budget_paise=100000,
    allergens=None,
    with_address=True,
):
    user = User(
        is_evaluation_user=True,
        is_active=True,
    )

    user.profile = UserProfile(
        diet=diet,
        city="Mumbai",
        default_budget_paise=budget_paise,
    )

    user.allergens = [
        UserAllergen(allergen=allergen)
        for allergen in (allergens or [])
    ]

    if with_address:
        user.addresses = [
            UserAddress(
                label="Home",
                address_line="Test delivery address",
                city="Mumbai",
                state="Maharashtra",
                postal_code="400001",
                latitude=Decimal("19.076000"),
                longitude=Decimal("72.877700"),
                is_default=True,
            )
        ]

    db_session.add(user)
    db_session.flush()

    return user


def find_dish(
    db_session,
    *,
    veg_type=None,
    restaurant_id=None,
    allergen=None,
    is_open=True,
):
    statement = (
        select(Dish)
        .join(Restaurant)
        .where(
            Restaurant.city == "Mumbai",
            Restaurant.is_open.is_(is_open),
        )
    )

    if veg_type is not None:
        statement = statement.where(
            Dish.veg_type == veg_type
        )

    if restaurant_id is not None:
        statement = statement.where(
            Dish.restaurant_id == restaurant_id
        )

    if allergen is not None:
        statement = (
            statement
            .join(
                DishAllergen,
                DishAllergen.dish_id == Dish.id,
            )
            .where(
                DishAllergen.allergen == allergen
            )
        )

    statement = statement.order_by(
        Dish.price_paise.asc(),
        Dish.id.asc(),
    )

    dish = db_session.scalar(statement)

    assert dish is not None, (
        f"No matching test dish found: "
        f"veg_type={veg_type}, "
        f"restaurant_id={restaurant_id}, "
        f"allergen={allergen}, "
        f"is_open={is_open}"
    )

    return dish


def find_two_dishes_same_restaurant(db_session):
    dishes = db_session.scalars(
        select(Dish)
        .join(Restaurant)
        .where(
            Restaurant.city == "Mumbai",
            Restaurant.is_open.is_(True),
        )
        .order_by(
            Dish.restaurant_id,
            Dish.id,
        )
    ).all()

    grouped = {}

    for dish in dishes:
        grouped.setdefault(
            dish.restaurant_id, []
        ).append(dish)

    for restaurant_id, items in grouped.items():
        if len(items) >= 2:
            return items[0], items[1]

    pytest.fail("Could not find two dishes at one open Mumbai restaurant.")


def create_order(db_session, user, dish):
    add_to_cart(
        db_session,
        user,
        dish_id=dish.id,
        quantity=1,
    )

    preview = preview_order(db_session, user)

    order = place_order(
        db_session,
        user,
        confirmation_id=UUID(preview["confirmation_id"]),
    )

    return preview, order


def assert_rule(code, operation):
    with pytest.raises(CommerceRuleViolation) as captured:
        operation()

    assert captured.value.code == code


def test_view_empty_cart(db_session):
    user = make_user(db_session)

    result = view_cart(db_session, user)

    assert result["cart"] is None


def test_add_to_cart_creates_budget_snapshot(db_session):
    user = make_user(db_session)
    dish = find_dish(db_session)

    result = add_to_cart(
        db_session,
        user,
        dish_id=dish.id,
        quantity=2,
    )

    cart = result["cart"]

    assert cart["budget_paise"] == 100000
    assert cart["item_count"] == 2
    assert cart["subtotal_paise"] == dish.price_paise * 2

    stored_cart = db_session.scalar(
        select(Cart).where(Cart.user_id == user.id)
    )

    assert stored_cart is not None
    assert stored_cart.budget_paise == 100000
    assert stored_cart.version >= 2


def test_cart_rejects_items_from_another_restaurant(db_session):
    user = make_user(db_session)

    first = find_dish(db_session)
    add_to_cart(db_session, user, dish_id=first.id)

    second = db_session.scalar(
        select(Dish)
        .join(Restaurant)
        .where(
            Restaurant.city == "Mumbai",
            Restaurant.is_open.is_(True),
            Dish.restaurant_id != first.restaurant_id,
        )
        .order_by(Dish.id)
    )

    assert second is not None

    assert_rule(
        "CART_RESTAURANT_MISMATCH",
        lambda: add_to_cart(
            db_session,
            user,
            dish_id=second.id,
        ),
    )


def test_vegetarian_user_cannot_add_nonvegetarian_dish(db_session):
    user = make_user(db_session, diet="veg")
    dish = find_dish(db_session, veg_type="nonveg")

    assert_rule(
        "DIETARY_MISMATCH",
        lambda: add_to_cart(
            db_session,
            user,
            dish_id=dish.id,
        ),
    )


def test_user_allergen_blocks_dish_addition(db_session):
    dish = find_dish(db_session, allergen="peanut")

    user = make_user(
        db_session,
        allergens=["peanut"],
    )

    assert_rule(
        "ALLERGEN_CONFLICT",
        lambda: add_to_cart(
            db_session,
            user,
            dish_id=dish.id,
        ),
    )


def test_closed_restaurant_rejects_cart_addition(db_session):
    user = make_user(db_session)
    dish = find_dish(db_session, is_open=False)

    assert_rule(
        "RESTAURANT_CLOSED",
        lambda: add_to_cart(
            db_session,
            user,
            dish_id=dish.id,
        ),
    )


def test_cart_enforces_budget(db_session):
    user = make_user(
        db_session,
        budget_paise=1,
    )
    dish = find_dish(db_session)

    assert_rule(
        "BUDGET_EXCEEDED",
        lambda: add_to_cart(
            db_session,
            user,
            dish_id=dish.id,
        ),
    )


def test_update_quantity_and_remove_item(db_session):
    user = make_user(db_session)
    dish = find_dish(db_session)

    add_to_cart(
        db_session,
        user,
        dish_id=dish.id,
    )

    updated = update_cart_quantity(
        db_session,
        user,
        dish_id=dish.id,
        quantity=3,
    )

    assert updated["cart"]["item_count"] == 3
    assert (
        updated["cart"]["subtotal_paise"]
        == dish.price_paise * 3
    )

    removed = remove_from_cart(
        db_session,
        user,
        dish_id=dish.id,
    )

    assert removed["cart"]["items"] == []
    assert removed["cart"]["restaurant"] is None


def test_update_quantity_revalidates_existing_dish_allergens(db_session):
    dish = db_session.scalar(
        select(Dish)
        .join(Restaurant)
        .where(
            Restaurant.city == "Mumbai",
            Restaurant.is_open.is_(True),
            ~Dish.allergens.any(
                DishAllergen.allergen == "peanut"
            ),
        )
        .order_by(Dish.id)
    )

    assert dish is not None

    user = make_user(
        db_session,
        allergens=["peanut"],
    )
    add_to_cart(db_session, user, dish_id=dish.id)

    dish.allergens.append(
        DishAllergen(allergen="peanut")
    )
    db_session.flush()

    assert_rule(
        "ALLERGEN_CONFLICT",
        lambda: update_cart_quantity(
            db_session,
            user,
            dish_id=dish.id,
            quantity=2,
        ),
    )


def test_clear_cart(db_session):
    user = make_user(db_session)
    dish = find_dish(db_session)

    add_to_cart(db_session, user, dish_id=dish.id)

    result = clear_cart(db_session, user)

    assert result["cart"]["items"] == []
    assert result["cart"]["restaurant"] is None


def test_checkout_requires_saved_default_address(db_session):
    user = make_user(
        db_session,
        with_address=False,
    )
    dish = find_dish(db_session)

    add_to_cart(db_session, user, dish_id=dish.id)

    assert_rule(
        "DELIVERY_ADDRESS_REQUIRED",
        lambda: preview_order(db_session, user),
    )


def test_preview_and_order_placement(db_session):
    user = make_user(db_session)
    dish = find_dish(db_session)

    add_to_cart(db_session, user, dish_id=dish.id)

    preview = preview_order(db_session, user)

    assert preview["total_paise"] > 0
    assert preview["confirmation_status"] == "PENDING"
    assert preview["cart_version"] >= 2
    assert preview["delivery_address"]

    result = place_order(
        db_session,
        user,
        confirmation_id=UUID(preview["confirmation_id"]),
    )

    assert result["status"] == "PLACED"
    assert result["idempotent_replay"] is False
    assert result["total_paise"] == preview["total_paise"]


def test_confirmation_cannot_be_reused_to_create_another_order(db_session):
    user = make_user(db_session)
    dish = find_dish(db_session)

    preview, first_order = create_order(
        db_session,
        user,
        dish,
    )

    second_order = place_order(
        db_session,
        user,
        confirmation_id=UUID(preview["confirmation_id"]),
    )

    assert second_order["order_id"] == first_order["order_id"]
    assert second_order["idempotent_replay"] is True

    order_count = db_session.scalar(
        select(func.count())
        .select_from(Order)
        .where(
            Order.confirmation_id
            == UUID(preview["confirmation_id"])
        )
    )

    assert order_count == 1


def test_cart_modification_invalidates_confirmation(db_session):
    user = make_user(db_session)
    first, second = find_two_dishes_same_restaurant(db_session)

    add_to_cart(db_session, user, dish_id=first.id)

    preview = preview_order(db_session, user)

    add_to_cart(db_session, user, dish_id=second.id)

    assert_rule(
        "CONFIRMATION_NOT_PENDING",
        lambda: place_order(
            db_session,
            user,
            confirmation_id=UUID(preview["confirmation_id"]),
        ),
    )


def test_order_can_be_cancelled_before_preparation(db_session):
    user = make_user(db_session)
    dish = find_dish(db_session)

    _, order = create_order(db_session, user, dish)

    cancelled = cancel_order(
        db_session,
        user,
        order_id=UUID(order["order_id"]),
    )

    assert cancelled["status"] == "CANCELLED"


def test_order_status_lifecycle(db_session):
    user = make_user(db_session)
    dish = find_dish(db_session)

    _, order = create_order(db_session, user, dish)
    order_id = UUID(order["order_id"])

    expected_statuses = [
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    ]

    for expected in expected_statuses:
        result = advance_order_status(
            db_session,
            order_id=order_id,
        )

        assert result["status"] == expected


def test_order_tracking_is_user_isolated(db_session):
    user = make_user(db_session)
    another_user = make_user(db_session)

    dish = find_dish(db_session)

    _, order = create_order(db_session, user, dish)

    assert_rule(
        "ORDER_NOT_FOUND",
        lambda: track_order(
            db_session,
            another_user,
            order_id=UUID(order["order_id"]),
        ),
    )


def test_exactly_2000_does_not_require_additional_confirmation(
    db_session,
):
    user = make_user(
        db_session,
        budget_paise=300000,
    )

    dish = find_dish(db_session)
    dish.price_paise = 200000
    db_session.flush()

    add_to_cart(
        db_session,
        user,
        dish_id=dish.id,
    )

    preview = preview_order(db_session, user)

    assert preview["total_paise"] == 200000
    assert preview["requires_additional_confirmation"] is False

    result = place_order(
        db_session,
        user,
        confirmation_id=UUID(preview["confirmation_id"]),
    )

    assert result["status"] == "PLACED"

    confirmation = db_session.get(
        OrderConfirmation,
        UUID(preview["confirmation_id"]),
    )

    assert confirmation.high_value_acknowledged is False


def test_above_2000_requires_additional_confirmation(
    db_session,
):
    user = make_user(
        db_session,
        budget_paise=300000,
    )

    dish = find_dish(db_session)
    dish.price_paise = 200001
    db_session.flush()

    add_to_cart(
        db_session,
        user,
        dish_id=dish.id,
    )

    preview = preview_order(db_session, user)
    confirmation_id = UUID(preview["confirmation_id"])

    assert preview["total_paise"] == 200001
    assert preview["requires_additional_confirmation"] is True

    # A second acknowledgement cannot be supplied before the first.
    assert_rule(
        "INITIAL_CONFIRMATION_REQUIRED",
        lambda: place_order(
            db_session,
            user,
            confirmation_id=confirmation_id,
            high_value_acknowledged=True,
        ),
    )

    confirmation = db_session.get(
        OrderConfirmation,
        confirmation_id,
    )

    assert confirmation.initial_confirmed_at is None
    assert confirmation.status == "PENDING"

    # First confirmation: record timestamp, but do not create an order.
    first_result = place_order(
        db_session,
        user,
        confirmation_id=confirmation_id,
    )

    assert (
        first_result["status"]
        == "AWAITING_ADDITIONAL_CONFIRMATION"
    )
    assert first_result["order_created"] is False

    confirmation = db_session.get(
        OrderConfirmation,
        confirmation_id,
    )

    assert confirmation.initial_confirmed_at is not None
    assert confirmation.high_value_acknowledged is False

    # A subsequent request without the additional acknowledgement
    # must still not create an order.
    second_attempt = place_order(
        db_session,
        user,
        confirmation_id=confirmation_id,
    )

    assert (
        second_attempt["status"]
        == "AWAITING_ADDITIONAL_CONFIRMATION"
    )

    # Separate second acknowledgement permits placement.
    result = place_order(
        db_session,
        user,
        confirmation_id=confirmation_id,
        high_value_acknowledged=True,
    )

    assert result["status"] == "PLACED"
    assert result["idempotent_replay"] is False

    confirmation = db_session.get(
        OrderConfirmation,
        confirmation_id,
    )

    assert confirmation.initial_confirmed_at is not None
    assert confirmation.high_value_acknowledged is True
    assert confirmation.status == "CONSUMED"
