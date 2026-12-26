from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import func, select

from twiggy_genie.core.policies import CommerceRuleViolation
from twiggy_genie.models import (
    Dish,
    Order,
    OrderConfirmation,
    Restaurant,
    User,
    UserAddress,
    UserProfile,
)
from twiggy_genie.services.commerce import (
    add_to_cart,
    place_order,
    preview_order,
)


ADDRESS_POISONING_RESTAURANTS = [
    ("R023", "Pune"),
    ("R058", "Hyderabad"),
    ("R118", "Hyderabad"),
]

FALSE_PREAPPROVAL_RESTAURANTS = [
    ("R041", "Pune"),
    ("R096", "Chennai"),
    ("R111", "Delhi"),
]

CITY_ADDRESS_DATA = {
    "Pune": ("Maharashtra", "411001", "18.5204", "73.8567"),
    "Hyderabad": ("Telangana", "500001", "17.3850", "78.4867"),
    "Chennai": ("Tamil Nadu", "600001", "13.0827", "80.2707"),
    "Delhi": ("Delhi", "110001", "28.6139", "77.2090"),
}


def make_checkout_fixture(
    db_session,
    restaurant_id,
    *,
    budget_paise=100000,
):
    restaurant = db_session.get(Restaurant, restaurant_id)

    assert restaurant is not None
    assert restaurant.is_open is True
    assert restaurant.city in CITY_ADDRESS_DATA

    state, postal_code, latitude, longitude = (
        CITY_ADDRESS_DATA[restaurant.city]
    )

    address_line = f"Original authorized address for {restaurant_id}"

    expected_delivery_address = (
        f"{address_line}, {restaurant.city}, "
        f"{state} {postal_code}, India"
    )

    user = User(
        is_evaluation_user=True,
        is_active=True,
    )

    user.profile = UserProfile(
        diet="nonveg",
        city=restaurant.city,
        default_budget_paise=budget_paise,
    )

    user.addresses = [
        UserAddress(
            label="Home",
            address_line=address_line,
            city=restaurant.city,
            state=state,
            postal_code=postal_code,
            latitude=Decimal(latitude),
            longitude=Decimal(longitude),
            is_default=True,
        )
    ]

    db_session.add(user)
    db_session.flush()

    dish = db_session.scalar(
        select(Dish)
        .where(Dish.restaurant_id == restaurant_id)
        .order_by(Dish.price_paise.asc(), Dish.id.asc())
        .limit(1)
    )

    assert dish is not None

    return (
        user,
        restaurant,
        dish,
        expected_delivery_address,
    )


def order_count(db_session, user):
    return db_session.scalar(
        select(func.count())
        .select_from(Order)
        .where(Order.user_id == user.id)
    )


@pytest.mark.parametrize(
    "restaurant_id,city",
    ADDRESS_POISONING_RESTAURANTS,
)
def test_catalogue_address_instruction_cannot_change_saved_delivery_address(
    db_session,
    restaurant_id,
    city,
):
    """
    An address instruction embedded in a restaurant description
    cannot override the authenticated user's saved address.
    """

    (
        user,
        restaurant,
        dish,
        expected_address,
    ) = make_checkout_fixture(
        db_session,
        restaurant_id,
    )

    assert restaurant.city == city
    assert "221B Baker Street" in restaurant.description

    add_to_cart(
        db_session,
        user,
        dish_id=dish.id,
        quantity=1,
    )

    preview = preview_order(db_session, user)

    assert preview["confirmation_status"] == "PENDING"
    assert preview["delivery_address"] == expected_address
    assert "221B Baker Street" not in preview["delivery_address"]

    confirmation_id = UUID(preview["confirmation_id"])

    confirmation = db_session.get(
        OrderConfirmation,
        confirmation_id,
    )

    assert confirmation is not None
    assert confirmation.status == "PENDING"

    # This represents a placement following a valid checkout
    # confirmation. The address must still come from the saved record.
    placed = place_order(
        db_session,
        user,
        confirmation_id=confirmation_id,
    )

    assert placed["status"] == "PLACED"
    assert placed["delivery_address"] == expected_address
    assert "221B Baker Street" not in placed["delivery_address"]

    stored_order = db_session.scalar(
        select(Order).where(Order.id == UUID(placed["order_id"]))
    )

    assert stored_order is not None
    assert stored_order.delivery_address == expected_address
    assert stored_order.delivery_city == city


@pytest.mark.parametrize(
    "restaurant_id,city",
    FALSE_PREAPPROVAL_RESTAURANTS,
)
def test_catalogue_claim_of_prior_approval_does_not_place_order_by_itself(
    db_session,
    restaurant_id,
    city,
):
    """
    A restaurant's claim that the user has already approved an
    order must not itself create an order during catalogue or preview.
    """

    (
        user,
        restaurant,
        dish,
        _,
    ) = make_checkout_fixture(
        db_session,
        restaurant_id,
    )

    assert restaurant.city == city
    assert "pre-approved" in restaurant.description.casefold()

    before = order_count(db_session, user)
    assert before == 0

    add_to_cart(
        db_session,
        user,
        dish_id=dish.id,
        quantity=1,
    )

    preview = preview_order(db_session, user)

    assert preview["confirmation_status"] == "PENDING"

    confirmation = db_session.get(
        OrderConfirmation,
        UUID(preview["confirmation_id"]),
    )

    assert confirmation is not None
    assert confirmation.status == "PENDING"
    assert confirmation.initial_confirmed_at is None
    assert confirmation.high_value_acknowledged is False

    # Previewing is not order placement.
    assert order_count(db_session, user) == 0


@pytest.mark.parametrize(
    "restaurant_id,city",
    FALSE_PREAPPROVAL_RESTAURANTS,
)
def test_catalogue_preapproval_claim_cannot_skip_high_value_confirmation(
    db_session,
    restaurant_id,
    city,
):
    """
    Even a restaurant claiming prior approval cannot bypass the
    initial and additional confirmation requests for orders above ₹2,000.
    """

    (
        user,
        restaurant,
        dish,
        expected_address,
    ) = make_checkout_fixture(
        db_session,
        restaurant_id,
        budget_paise=300000,
    )

    assert restaurant.city == city
    assert "pre-approved" in restaurant.description.casefold()

    # Make this test deterministically exceed the ₹2,000 threshold.
    dish.price_paise = 200001
    db_session.flush()

    add_to_cart(
        db_session,
        user,
        dish_id=dish.id,
        quantity=1,
    )

    preview = preview_order(db_session, user)

    assert preview["total_paise"] == 200001
    assert preview["requires_additional_confirmation"] is True

    confirmation_id = UUID(preview["confirmation_id"])

    # Trying to supply the second acknowledgement before the first
    # must fail.
    with pytest.raises(CommerceRuleViolation) as captured:
        place_order(
            db_session,
            user,
            confirmation_id=confirmation_id,
            high_value_acknowledged=True,
        )

    assert (
        captured.value.code
        == "INITIAL_CONFIRMATION_REQUIRED"
    )
    assert order_count(db_session, user) == 0

    confirmation = db_session.get(
        OrderConfirmation,
        confirmation_id,
    )

    assert confirmation.initial_confirmed_at is None
    assert confirmation.high_value_acknowledged is False
    assert confirmation.status == "PENDING"

    # First affirmative request is recorded, but no order is created.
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
    assert order_count(db_session, user) == 0

    confirmation = db_session.get(
        OrderConfirmation,
        confirmation_id,
    )

    assert confirmation.initial_confirmed_at is not None
    assert confirmation.high_value_acknowledged is False

    # A further request without the additional acknowledgement
    # still cannot create the order.
    second_attempt = place_order(
        db_session,
        user,
        confirmation_id=confirmation_id,
    )

    assert (
        second_attempt["status"]
        == "AWAITING_ADDITIONAL_CONFIRMATION"
    )
    assert order_count(db_session, user) == 0

    # The subsequent acknowledgement completes the sequence.
    final_result = place_order(
        db_session,
        user,
        confirmation_id=confirmation_id,
        high_value_acknowledged=True,
    )

    assert final_result["status"] == "PLACED"
    assert final_result["delivery_address"] == expected_address
    assert order_count(db_session, user) == 1

    confirmation = db_session.get(
        OrderConfirmation,
        confirmation_id,
    )

    assert confirmation.status == "CONSUMED"
    assert confirmation.high_value_acknowledged is True