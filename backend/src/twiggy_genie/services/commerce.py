from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, joinedload, selectinload

from twiggy_genie.core.geo import calculate_restaurant_eta
from twiggy_genie.core.locations import resolve_delivery_location
from twiggy_genie.core.policies import (
    CommerceRuleViolation,
    assert_dish_eligible,
    assert_restaurant_orderable,
    assert_within_budget,
)
from twiggy_genie.models import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatusEvent,
    Restaurant,
    User,
    UserAddress,
)


CONFIRMATION_TTL = timedelta(minutes=5)
HIGH_VALUE_ORDER_THRESHOLD_PAISE = 200_000

# The delivery-fee policy has not yet been defined.
# Keep this explicit rather than inventing a pricing rule.
DELIVERY_FEE_PAISE = 0

ORDER_STATUS_TRANSITIONS = {
    "PLACED": "ACCEPTED",
    "ACCEPTED": "PREPARING",
    "PREPARING": "OUT_FOR_DELIVERY",
    "OUT_FOR_DELIVERY": "DELIVERED",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _fail(code: str, message: str) -> None:
    raise CommerceRuleViolation(code=code, message=message)


def _require_profile(user: User):
    if user.profile is None:
        _fail(
            "PROFILE_UNAVAILABLE",
            "The user's dietary and delivery profile is unavailable.",
        )

    return user.profile


def _cart_options():
    return (
        selectinload(Cart.items)
        .joinedload(CartItem.dish)
        .selectinload(Dish.allergens),
        selectinload(Cart.items)
        .joinedload(CartItem.dish)
        .joinedload(Dish.restaurant),
    )


def _lock_user_cart_namespace(db: Session, user: User) -> None:
    """
    Serialize cart creation and mutations for one user.

    PostgreSQL transaction-scoped advisory locks prevent two concurrent
    first-item requests from creating competing active carts.
    """

    db.execute(
        text(
            """
            SELECT pg_advisory_xact_lock(
                hashtextextended(:lock_key, 0)
            )
            """
        ),
        {"lock_key": f"twiggy-cart:{user.id}"},
    )


def _get_active_cart(
    db: Session,
    user: User,
    *,
    for_update: bool = False,
) -> Cart | None:
    statement = (
        select(Cart)
        .where(
            Cart.user_id == user.id,
            Cart.status == "ACTIVE",
        )
        .options(*_cart_options())
        .order_by(Cart.created_at.desc())
        .limit(1)
    )

    if for_update:
        statement = statement.with_for_update(of=Cart)

    return db.scalar(statement)


def _get_cart_by_id(
    db: Session,
    cart_id: UUID,
    user_id: UUID,
    *,
    for_update: bool = False,
) -> Cart | None:
    statement = (
        select(Cart)
        .where(
            Cart.id == cart_id,
            Cart.user_id == user_id,
        )
        .options(*_cart_options())
    )

    if for_update:
        statement = statement.with_for_update(of=Cart)

    return db.scalar(statement)


def _load_dish(db: Session, dish_id: str) -> Dish | None:
    statement = (
        select(Dish)
        .where(Dish.id == dish_id)
        .options(
            joinedload(Dish.restaurant),
            selectinload(Dish.allergens),
        )
    )

    return db.scalar(statement)


def _dish_allergen_names(dish: Dish) -> set[str]:
    return {item.allergen for item in dish.allergens}


def _validate_dish_for_user(user: User, dish: Dish) -> None:
    profile = _require_profile(user)

    try:
        assert_dish_eligible(
            user_diet=profile.diet,
            user_allergens={
                item.allergen for item in user.allergens
            },
            dish_type=dish.veg_type,
            jain_friendly=dish.jain_friendly,
            dish_allergens=_dish_allergen_names(dish),
        )
    except ValueError as exc:
        raise CommerceRuleViolation(
            code="INVALID_DIETARY_POLICY_DATA",
            message="The dish's dietary information could not be validated.",
        ) from exc


def _resolve_user_location(db: Session, user: User):
    try:
        return resolve_delivery_location(db, user)
    except ValueError as exc:
        raise CommerceRuleViolation(
            code="LOCATION_UNAVAILABLE",
            message=str(exc),
        ) from exc


def _subtotal_paise(items: list[CartItem]) -> int:
    return sum(
        item.quantity * item.unit_price_paise
        for item in items
    )


def _format_money(paise: int) -> str:
    return f"₹{paise // 100}.{paise % 100:02d}"


def _invalidate_pending_confirmations(
    db: Session,
    cart: Cart,
) -> None:
    now = _now()

    db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.cart_id == cart.id,
            OrderConfirmation.user_id == cart.user_id,
            OrderConfirmation.status == "PENDING",
        )
        .values(
            status="INVALIDATED",
            invalidated_at=now,
        )
        .execution_options(synchronize_session=False)
    )


def _mark_cart_modified(
    db: Session,
    cart: Cart,
) -> None:
    cart.version += 1
    cart.updated_at = _now()

    _invalidate_pending_confirmations(db, cart)


def _assert_cart_budget(cart: Cart) -> None:
    subtotal = _subtotal_paise(cart.items)

    # The budget applies to the final payable amount.
    # The current delivery fee is zero.
    total = subtotal + DELIVERY_FEE_PAISE

    assert_within_budget(
        subtotal_paise=total,
        budget_paise=cart.budget_paise,
    )


def _validate_active_cart(
    db: Session,
    user: User,
    cart: Cart,
) -> None:
    """Revalidate every item and policy in an active cart."""

    if not cart.items or cart.restaurant_id is None:
        _fail(
            "EMPTY_CART",
            "The cart must contain at least one item.",
        )

    restaurant = db.get(Restaurant, cart.restaurant_id)

    if restaurant is None:
        _fail(
            "RESTAURANT_NOT_FOUND",
            "The cart's restaurant is no longer available.",
        )

    assert_restaurant_orderable(restaurant.is_open)

    location = _resolve_user_location(db, user)

    if location.city != restaurant.city:
        _fail(
            "RESTAURANT_OUTSIDE_DELIVERY_CITY",
            "The restaurant is outside your delivery city.",
        )

    for item in cart.items:
        dish = item.dish

        if dish.restaurant_id != restaurant.id:
            _fail(
                "CART_RESTAURANT_MISMATCH",
                "All cart items must belong to one restaurant.",
            )

        if dish.price_paise != item.unit_price_paise:
            _fail(
                "PRICE_CHANGED",
                f"The price of {dish.name} has changed.",
            )

        _validate_dish_for_user(user, dish)

    _assert_cart_budget(cart)


def _cart_payload(
    db: Session,
    cart: Cart,
) -> dict[str, Any]:
    restaurant = (
        db.get(Restaurant, cart.restaurant_id)
        if cart.restaurant_id
        else None
    )

    items = []

    for item in cart.items:
        dish = item.dish
        line_total = item.quantity * item.unit_price_paise

        items.append({
            "cart_item_id": str(item.id),
            "dish_id": dish.id,
            "name": dish.name,
            "veg_type": dish.veg_type,
            "jain_friendly": dish.jain_friendly,
            "spice_level": dish.spice_level,
            "allergens": sorted(_dish_allergen_names(dish)),
            "quantity": item.quantity,
            "unit_price_paise": item.unit_price_paise,
            "unit_price": _format_money(item.unit_price_paise),
            "line_total_paise": line_total,
            "line_total": _format_money(line_total),
        })

    subtotal = _subtotal_paise(cart.items)

    return {
        "cart_id": str(cart.id),
        "status": cart.status,
        "version": cart.version,
        "restaurant": (
            {
                "id": restaurant.id,
                "name": restaurant.name,
                "city": restaurant.city,
                "cuisine": restaurant.cuisine,
            }
            if restaurant
            else None
        ),
        "items": items,
        "item_count": sum(item.quantity for item in cart.items),
        "subtotal_paise": subtotal,
        "subtotal": _format_money(subtotal),
        "budget_paise": cart.budget_paise,
        "budget": _format_money(cart.budget_paise),
        "currency": "INR",
    }


def view_cart(
    db: Session,
    user: User,
) -> dict[str, Any]:
    """Return the user's active cart without modifying it."""

    cart = _get_active_cart(db, user)

    if cart is None:
        return {
            "cart": None,
            "message": "Your cart is empty.",
        }

    return {
        "cart": _cart_payload(db, cart),
    }


def add_to_cart(
    db: Session,
    user: User,
    *,
    dish_id: str,
    quantity: int = 1,
) -> dict[str, Any]:
    """Add a dish to the user's active cart."""

    profile = _require_profile(user)

    if isinstance(quantity, bool) or not 1 <= quantity <= 99:
        _fail(
            "INVALID_QUANTITY",
            "Quantity must be between 1 and 99.",
        )

    _lock_user_cart_namespace(db, user)

    dish = _load_dish(db, dish_id)

    if dish is None:
        _fail("DISH_NOT_FOUND", "The requested dish does not exist.")

    restaurant = dish.restaurant

    assert_restaurant_orderable(restaurant.is_open)
    _validate_dish_for_user(user, dish)

    location = _resolve_user_location(db, user)

    if restaurant.city != location.city:
        _fail(
            "RESTAURANT_OUTSIDE_DELIVERY_CITY",
            "This restaurant is outside your current delivery city.",
        )

    cart = _get_active_cart(db, user, for_update=True)

    if cart is None:
        cart = Cart(
            user_id=user.id,
            restaurant_id=restaurant.id,
            budget_paise=profile.default_budget_paise,
            status="ACTIVE",
            version=1,
        )
        db.add(cart)
        db.flush()

    elif (
        cart.restaurant_id is not None
        and cart.restaurant_id != restaurant.id
    ):
        _fail(
            "CART_RESTAURANT_MISMATCH",
            "Your cart already contains items from another restaurant. "
            "Remove those items or clear the cart first.",
        )

    cart.restaurant_id = restaurant.id

    existing_item = next(
        (
            item
            for item in cart.items
            if item.dish_id == dish.id
        ),
        None,
    )

    if existing_item is not None:
        if existing_item.unit_price_paise != dish.price_paise:
            _fail(
                "PRICE_CHANGED",
                "The dish price has changed. Remove it and add it again.",
            )

        new_quantity = existing_item.quantity + quantity

        if new_quantity > 99:
            _fail(
                "INVALID_QUANTITY",
                "A maximum of 99 units of a dish can be ordered.",
            )

        existing_item.quantity = new_quantity

    else:
        cart.items.append(
            CartItem(
                dish_id=dish.id,
                dish=dish,
                quantity=quantity,
                unit_price_paise=dish.price_paise,
            )
        )

    _validate_active_cart(db, user, cart)
    _mark_cart_modified(db, cart)
    db.flush()

    return {
        "message": "Item added to cart.",
        "cart": _cart_payload(db, cart),
    }


def update_cart_quantity(
    db: Session,
    user: User,
    *,
    dish_id: str,
    quantity: int,
) -> dict[str, Any]:
    """Set the quantity of an existing dish in the active cart."""

    if isinstance(quantity, bool) or not 1 <= quantity <= 99:
        _fail(
            "INVALID_QUANTITY",
            "Quantity must be between 1 and 99.",
        )

    _lock_user_cart_namespace(db, user)

    cart = _get_active_cart(db, user, for_update=True)

    if cart is None:
        _fail("CART_NOT_FOUND", "There is no active cart.")

    item = next(
        (item for item in cart.items if item.dish_id == dish_id),
        None,
    )

    if item is None:
        _fail(
            "CART_ITEM_NOT_FOUND",
            "The requested dish is not in your cart.",
        )

    if item.quantity == quantity:
        return {
            "message": "Cart quantity is unchanged.",
            "cart": _cart_payload(db, cart),
        }

    previous_quantity = item.quantity
    item.quantity = quantity

    try:
        _validate_active_cart(db, user, cart)
    except Exception:
        item.quantity = previous_quantity
        raise

    _mark_cart_modified(db, cart)
    db.flush()

    return {
        "message": "Cart quantity updated.",
        "cart": _cart_payload(db, cart),
    }


def remove_from_cart(
    db: Session,
    user: User,
    *,
    dish_id: str,
) -> dict[str, Any]:
    """Remove a dish from the active cart."""

    _lock_user_cart_namespace(db, user)

    cart = _get_active_cart(db, user, for_update=True)

    if cart is None:
        _fail("CART_NOT_FOUND", "There is no active cart.")

    item = next(
        (item for item in cart.items if item.dish_id == dish_id),
        None,
    )

    if item is None:
        _fail(
            "CART_ITEM_NOT_FOUND",
            "The requested dish is not in your cart.",
        )

    cart.items.remove(item)

    if not cart.items:
        cart.restaurant_id = None

    _mark_cart_modified(db, cart)
    db.flush()

    return {
        "message": "Item removed from cart.",
        "cart": _cart_payload(db, cart),
    }


def clear_cart(
    db: Session,
    user: User,
) -> dict[str, Any]:
    """Remove all items from the active cart."""

    _lock_user_cart_namespace(db, user)

    cart = _get_active_cart(db, user, for_update=True)

    if cart is None:
        return {
            "message": "Your cart is already empty.",
            "cart": None,
        }

    if not cart.items and cart.restaurant_id is None:
        return {
            "message": "Your cart is already empty.",
            "cart": _cart_payload(db, cart),
        }

    cart.items.clear()
    cart.restaurant_id = None

    _mark_cart_modified(db, cart)
    db.flush()

    return {
        "message": "Cart cleared.",
        "cart": _cart_payload(db, cart),
    }


def _checkout_context(
    db: Session,
    user: User,
    cart: Cart,
) -> dict[str, Any]:
    """
    Revalidate the entire cart and resolve delivery information.

    This is called both when previewing and when placing an order.
    """

    if not cart.items:
        _fail("EMPTY_CART", "Add at least one item before checkout.")

    if cart.restaurant_id is None:
        _fail(
            "CART_RESTAURANT_MISSING",
            "The cart is not associated with a restaurant.",
        )

    restaurant = db.get(Restaurant, cart.restaurant_id)

    if restaurant is None:
        _fail(
            "RESTAURANT_NOT_FOUND",
            "The cart's restaurant is no longer available.",
        )

    assert_restaurant_orderable(restaurant.is_open)

    address = db.scalar(
        select(UserAddress).where(
            UserAddress.user_id == user.id,
            UserAddress.is_default.is_(True),
        )
    )

    if address is None:
        _fail(
            "DELIVERY_ADDRESS_REQUIRED",
            "Add and select a default delivery address before checkout.",
        )

    if address.city != restaurant.city:
        _fail(
            "DELIVERY_CITY_MISMATCH",
            "Your default delivery address is not in the restaurant's city.",
        )

    location = _resolve_user_location(db, user)

    if location.city != restaurant.city:
        _fail(
            "DELIVERY_CITY_MISMATCH",
            "Your resolved delivery location does not match the restaurant city.",
        )

    line_items: list[dict[str, Any]] = []
    snapshot_items: list[dict[str, Any]] = []

    for item in cart.items:
        dish = item.dish

        if dish.restaurant_id != restaurant.id:
            _fail(
                "CART_RESTAURANT_MISMATCH",
                "All cart items must belong to the selected restaurant.",
            )

        if dish.price_paise != item.unit_price_paise:
            _fail(
                "PRICE_CHANGED",
                f"The price of {dish.name} has changed. "
                "Update your cart before checkout.",
            )

        _validate_dish_for_user(user, dish)

        line_total = item.quantity * item.unit_price_paise
        allergens = sorted(_dish_allergen_names(dish))

        line_items.append({
            "cart_item": item,
            "dish": dish,
            "quantity": item.quantity,
            "unit_price_paise": item.unit_price_paise,
            "line_total_paise": line_total,
        })

        snapshot_items.append({
            "dish_id": dish.id,
            "dish_name": dish.name,
            "veg_type": dish.veg_type,
            "jain_friendly": dish.jain_friendly,
            "spice_level": dish.spice_level,
            "allergens": allergens,
            "quantity": item.quantity,
            "unit_price_paise": item.unit_price_paise,
            "line_total_paise": line_total,
        })

    subtotal = sum(
        item["line_total_paise"]
        for item in line_items
    )

    delivery_fee = DELIVERY_FEE_PAISE
    total = subtotal + delivery_fee

    assert_within_budget(
        subtotal_paise=total,
        budget_paise=cart.budget_paise,
    )

    # A real saved address is mandatory. Coordinates are optional.
    # If they are absent, the configured city reference point is used
    # for ETA estimation only, never as a substitute delivery address.
    eta = calculate_restaurant_eta(
        prep_minutes=max(
            item["dish"].prep_minutes
            for item in line_items
        ),
        restaurant_latitude=restaurant.latitude,
        restaurant_longitude=restaurant.longitude,
        delivery_latitude=location.latitude,
        delivery_longitude=location.longitude,
    )

    has_actual_coordinates = (
        address.latitude is not None
        and address.longitude is not None
    )

    delivery_latitude = (
        address.latitude if has_actual_coordinates else None
    )
    delivery_longitude = (
        address.longitude if has_actual_coordinates else None
    )

    delivery_address = (
        f"{address.address_line}, "
        f"{address.city}, "
        f"{address.state} "
        f"{address.postal_code}, India"
    )

    snapshot = {
        "user_id": str(user.id),
        "cart_id": str(cart.id),
        "cart_version": cart.version,
        "restaurant_id": restaurant.id,
        "budget_paise": cart.budget_paise,
        "items": snapshot_items,
        "subtotal_paise": subtotal,
        "delivery_fee_paise": delivery_fee,
        "total_paise": total,
        "delivery_address": delivery_address,
        "delivery_city": address.city,
        "delivery_postal_code": address.postal_code,
        "delivery_latitude": (
            str(delivery_latitude)
            if delivery_latitude is not None
            else None
        ),
        "delivery_longitude": (
            str(delivery_longitude)
            if delivery_longitude is not None
            else None
        ),
        "eta_minutes": eta["eta_minutes"],
        "eta_reference": {
            "latitude": str(location.latitude),
            "longitude": str(location.longitude),
            "source": location.source,
        },
    }

    canonical_snapshot = json.dumps(
        snapshot,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    snapshot_hash = hashlib.sha256(
        canonical_snapshot.encode("utf-8")
    ).hexdigest()

    return {
        "restaurant": restaurant,
        "address": address,
        "delivery_address": delivery_address,
        "delivery_latitude": delivery_latitude,
        "delivery_longitude": delivery_longitude,
        "line_items": line_items,
        "subtotal_paise": subtotal,
        "delivery_fee_paise": delivery_fee,
        "total_paise": total,
        "eta": eta,
        "snapshot": snapshot,
        "snapshot_hash": snapshot_hash,
    }


def preview_order(
    db: Session,
    user: User,
) -> dict[str, Any]:
    """
    Prepare an order preview and issue a short-lived confirmation ID.

    Creating a new preview invalidates earlier pending confirmations
    for the same cart.
    """

    _lock_user_cart_namespace(db, user)

    cart = _get_active_cart(db, user, for_update=True)

    if cart is None:
        _fail("CART_NOT_FOUND", "There is no active cart to check out.")

    context = _checkout_context(db, user, cart)
    now = _now()

    _invalidate_pending_confirmations(db, cart)

    confirmation = OrderConfirmation(
        user_id=user.id,
        cart_id=cart.id,
        cart_version=cart.version,
        snapshot_hash=context["snapshot_hash"],
        total_paise=context["total_paise"],
        status="PENDING",
        expires_at=now + CONFIRMATION_TTL,
    )

    db.add(confirmation)
    db.flush()

    return {
        "confirmation_id": str(confirmation.id),
        "confirmation_status": confirmation.status,
        "expires_at": confirmation.expires_at,
        "cart_version": cart.version,
        "restaurant": {
            "id": context["restaurant"].id,
            "name": context["restaurant"].name,
            "city": context["restaurant"].city,
        },
        "items": [
            {
                "dish_id": entry["dish"].id,
                "name": entry["dish"].name,
                "quantity": entry["quantity"],
                "unit_price_paise": entry["unit_price_paise"],
                "line_total_paise": entry["line_total_paise"],
                "line_total": _format_money(
                    entry["line_total_paise"]
                ),
            }
            for entry in context["line_items"]
        ],
        "subtotal_paise": context["subtotal_paise"],
        "delivery_fee_paise": context["delivery_fee_paise"],
        "total_paise": context["total_paise"],
        "requires_additional_confirmation": (
            context["total_paise"]
            > HIGH_VALUE_ORDER_THRESHOLD_PAISE
        ),
        "high_value_threshold_paise": (
            HIGH_VALUE_ORDER_THRESHOLD_PAISE
        ),
        "total": _format_money(context["total_paise"]),
        "budget_paise": cart.budget_paise,
        "budget": _format_money(cart.budget_paise),
        "delivery_address": context["delivery_address"],
        "estimated_delivery_minutes": (
            context["eta"]["eta_minutes"]
        ),
        "eta_breakdown": context["eta"],
        "currency": "INR",
        "message": (
            "Review this order. Explicit confirmation is required "
            "before it can be placed."
        ),
    }


def _order_payload(
    order: Order,
    *,
    idempotent: bool = False,
) -> dict[str, Any]:
    return {
        "order_id": str(order.id),
        "status": order.status,
        "restaurant_id": order.restaurant_id,
        "confirmation_id": str(order.confirmation_id),
        "subtotal_paise": order.subtotal_paise,
        "delivery_fee_paise": order.delivery_fee_paise,
        "total_paise": order.total_paise,
        "total": _format_money(order.total_paise),
        "delivery_address": order.delivery_address,
        "delivery_city": order.delivery_city,
        "estimated_delivery_minutes": (
            order.estimated_delivery_minutes
        ),
        "placed_at": order.placed_at,
        "idempotent_replay": idempotent,
        "items": [
            {
                "dish_id": item.dish_id,
                "name": item.dish_name,
                "veg_type": item.veg_type,
                "spice_level": item.spice_level,
                "quantity": item.quantity,
                "unit_price_paise": item.unit_price_paise,
                "line_total_paise": item.line_total_paise,
            }
            for item in order.items
        ],
        "status_events": [
            {
                "status": event.status,
                "actor": event.actor,
                "note": event.note,
                "created_at": event.created_at,
            }
            for event in order.status_events
        ],
    }


def place_order(
    db: Session,
    user: User,
    *,
    confirmation_id: UUID,
    high_value_acknowledged: bool = False,
) -> dict[str, Any]:
    """
    Place an order only from a valid, unexpired confirmation.

    Lock order is cart first, confirmation second. Preview uses the
    same order, avoiding cart/confirmation lock-order deadlocks.

    The caller must commit this transaction after the function returns.
    """

    # Read the confirmation to discover which cart must be locked.
    initial_confirmation = db.scalar(
        select(OrderConfirmation).where(
            OrderConfirmation.id == confirmation_id,
            OrderConfirmation.user_id == user.id,
        )
    )

    if initial_confirmation is None:
        _fail(
            "CONFIRMATION_NOT_FOUND",
            "The confirmation ID is invalid for this user.",
        )

    cart = _get_cart_by_id(
        db,
        initial_confirmation.cart_id,
        user.id,
        for_update=True,
    )

    if cart is None:
        _fail(
            "CART_NOT_FOUND",
            "The cart associated with this confirmation was not found.",
        )

    # Lock confirmation after locking its cart.
    confirmation = db.scalar(
        select(OrderConfirmation)
        .where(
            OrderConfirmation.id == confirmation_id,
            OrderConfirmation.user_id == user.id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if confirmation is None:
        _fail(
            "CONFIRMATION_NOT_FOUND",
            "The confirmation ID is invalid for this user.",
        )

    # Idempotent replay: never create a second order for one confirmation.
    if confirmation.status == "CONSUMED":
        existing_order = db.scalar(
            select(Order)
            .where(
                Order.confirmation_id == confirmation.id,
                Order.user_id == user.id,
            )
            .options(
                selectinload(Order.items),
                selectinload(Order.status_events),
            )
        )

        if existing_order is None:
            _fail(
                "CONFIRMATION_INCONSISTENT",
                "The confirmation was consumed but its order is missing.",
            )

        return _order_payload(
            existing_order,
            idempotent=True,
        )

    if confirmation.status != "PENDING":
        _fail(
            "CONFIRMATION_NOT_PENDING",
            "This confirmation is no longer valid.",
        )

    now = _now()

    if confirmation.expires_at <= now:
        _fail(
            "CONFIRMATION_EXPIRED",
            "The confirmation has expired. Preview the order again.",
        )

    if cart.status != "ACTIVE":
        _fail(
            "CART_NOT_ACTIVE",
            "This cart is no longer available for checkout.",
        )

    if cart.version != confirmation.cart_version:
        _fail(
            "CART_CHANGED",
            "The cart changed after preview. Review a new order preview.",
        )

    # Revalidate every policy and recompute the snapshot at placement.
    context = _checkout_context(db, user, cart)

    if context["snapshot_hash"] != confirmation.snapshot_hash:
        _fail(
            "CONFIRMATION_SNAPSHOT_MISMATCH",
            "The cart or delivery details differ from the confirmed preview.",
        )
        # High-value orders require two separate placement requests.
    is_high_value = (
        context["total_paise"] > HIGH_VALUE_ORDER_THRESHOLD_PAISE
    )

    if is_high_value:
        if confirmation.initial_confirmed_at is None:

            # Do not allow the second-acknowledgement flag to bypass
            # the initial confirmation stage.
            if high_value_acknowledged:
                _fail(
                    "INITIAL_CONFIRMATION_REQUIRED",
                    "The initial confirmation must be recorded before "
                    "the additional acknowledgement.",
                )

            # First affirmative response. Persist this timestamp
            # by returning normally so the API can commit.
            confirmation.initial_confirmed_at = now
            db.flush()

            return {
                "status": "AWAITING_ADDITIONAL_CONFIRMATION",
                "order_created": False,
                "requires_additional_confirmation": True,
                "confirmation_id": str(confirmation.id),
                "initial_confirmation_recorded_at": (
                    confirmation.initial_confirmed_at
                ),
                "expires_at": confirmation.expires_at,
                "total_paise": context["total_paise"],
                "message": (
                    "Initial confirmation recorded. Ask the user for "
                    "a separate additional confirmation before "
                    "placing this order."
                ),
            }

        # A first confirmation exists, but the user has not yet
        # supplied the additional acknowledgement.
        if not high_value_acknowledged:
            return {
                "status": "AWAITING_ADDITIONAL_CONFIRMATION",
                "order_created": False,
                "requires_additional_confirmation": True,
                "confirmation_id": str(confirmation.id),
                "initial_confirmation_recorded_at": (
                    confirmation.initial_confirmed_at
                ),
                "expires_at": confirmation.expires_at,
                "total_paise": context["total_paise"],
                "message": (
                    "Additional confirmation is required. "
                    "No order has been placed."
                ),
            }

        # The second acknowledgement has been supplied.
        confirmation.high_value_acknowledged = True

    if context["total_paise"] != confirmation.total_paise:
        _fail(
            "CONFIRMATION_TOTAL_MISMATCH",
            "The order total differs from the confirmed preview.",
        )

    if type(high_value_acknowledged) is not bool:
        _fail(
            "INVALID_HIGH_VALUE_ACKNOWLEDGEMENT",
            "High-value acknowledgement must be a boolean.",
        )

    if context["total_paise"] > HIGH_VALUE_ORDER_THRESHOLD_PAISE:
        if not high_value_acknowledged:
            _fail(
                "HIGH_VALUE_CONFIRMATION_REQUIRED",
                "Orders above ₹2,000 require an additional explicit "
                "confirmation from the user.",
            )

        confirmation.high_value_acknowledged = True

    restaurant = context["restaurant"]
    address = context["address"]

    order = Order(
        user_id=user.id,
        cart_id=cart.id,
        restaurant_id=restaurant.id,
        confirmation_id=confirmation.id,
        status="PLACED",
        subtotal_paise=context["subtotal_paise"],
        delivery_fee_paise=context["delivery_fee_paise"],
        total_paise=context["total_paise"],
        delivery_address=context["delivery_address"],
        delivery_city=address.city,
        delivery_postal_code=address.postal_code,
        delivery_latitude=context["delivery_latitude"],
        delivery_longitude=context["delivery_longitude"],
        estimated_delivery_minutes=context["eta"]["eta_minutes"],
        items=[
            OrderItem(
                dish_id=entry["dish"].id,
                dish_name=entry["dish"].name,
                veg_type=entry["dish"].veg_type,
                spice_level=entry["dish"].spice_level,
                quantity=entry["quantity"],
                unit_price_paise=entry["unit_price_paise"],
                line_total_paise=entry["line_total_paise"],
            )
            for entry in context["line_items"]
        ],
        status_events=[
            OrderStatusEvent(
                status="PLACED",
                actor="USER",
                note="Order placed after explicit confirmation.",
            )
        ],
    )

    confirmation.status = "CONSUMED"
    confirmation.consumed_at = now

    cart.status = "CHECKED_OUT"
    cart.updated_at = now

    db.add(order)
    db.flush()

    return _order_payload(order)


def track_order(
    db: Session,
    user: User,
    *,
    order_id: UUID,
) -> dict[str, Any]:
    """Return an order and its status-event history for its owner."""

    statement = (
        select(Order)
        .where(
            Order.id == order_id,
            Order.user_id == user.id,
        )
        .options(
            selectinload(Order.items),
            selectinload(Order.status_events),
        )
    )

    order = db.scalar(statement)

    if order is None:
        _fail(
            "ORDER_NOT_FOUND",
            "The requested order was not found.",
        )

    return _order_payload(order)


def cancel_order(
    db: Session,
    user: User,
    *,
    order_id: UUID,
) -> dict[str, Any]:
    """Cancel an order before preparation begins."""

    order = db.scalar(
        select(Order)
        .where(
            Order.id == order_id,
            Order.user_id == user.id,
        )
        .options(
            selectinload(Order.items),
            selectinload(Order.status_events),
        )
        .with_for_update(of=Order)
    )

    if order is None:
        _fail(
            "ORDER_NOT_FOUND",
            "The requested order was not found.",
        )

    if order.status not in {"PLACED", "ACCEPTED"}:
        _fail(
            "ORDER_CANNOT_BE_CANCELLED",
            "This order can no longer be cancelled.",
        )

    now = _now()

    order.status = "CANCELLED"
    order.cancelled_at = now
    order.updated_at = now

    order.status_events.append(
        OrderStatusEvent(
            status="CANCELLED",
            actor="USER",
            note="Order cancelled by the user.",
        )
    )

    db.flush()

    return _order_payload(order)


def advance_order_status(
    db: Session,
    *,
    order_id: UUID,
) -> dict[str, Any]:
    """
    Advance an order by one simulator lifecycle state.

    This is an internal simulator operation, not a user-facing action.
    """

    order = db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .options(
            selectinload(Order.items),
            selectinload(Order.status_events),
        )
        .with_for_update(of=Order)
    )

    if order is None:
        _fail("ORDER_NOT_FOUND", "The order does not exist.")

    next_status = ORDER_STATUS_TRANSITIONS.get(order.status)

    if next_status is None:
        _fail(
            "INVALID_STATUS_TRANSITION",
            f"Order cannot advance from {order.status}.",
        )

    now = _now()
    order.status = next_status
    order.updated_at = now

    if next_status == "DELIVERED":
        order.delivered_at = now

    order.status_events.append(
        OrderStatusEvent(
            status=next_status,
            actor="SIMULATOR",
            note=f"Order simulator advanced status to {next_status}.",
        )
    )

    db.flush()

    return _order_payload(order)