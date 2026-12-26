from collections.abc import Callable
from typing import Any
from urllib import response
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Response,
    status,
)
from sqlalchemy.orm import Session

from twiggy_genie.api.dependencies import get_current_user
from twiggy_genie.core.policies import CommerceRuleViolation
from twiggy_genie.db.session import get_db
from twiggy_genie.models import User
from twiggy_genie.schemas.commerce import (
    CartItemAddRequest,
    CartQuantityUpdateRequest,
    OrderPlacementRequest,
)
from twiggy_genie.services.commerce import (
    add_to_cart as add_to_cart_service,
    cancel_order as cancel_order_service,
    clear_cart as clear_cart_service,
    place_order as place_order_service,
    preview_order as preview_order_service,
    remove_from_cart as remove_from_cart_service,
    track_order as track_order_service,
    update_cart_quantity as update_cart_quantity_service,
    view_cart as view_cart_service,
)


router = APIRouter(
    prefix="/api",
    tags=["Commerce"],
)


NOT_FOUND_CODES = {
    "DISH_NOT_FOUND",
    "CART_NOT_FOUND",
    "CART_ITEM_NOT_FOUND",
    "RESTAURANT_NOT_FOUND",
    "ORDER_NOT_FOUND",
    "CONFIRMATION_NOT_FOUND",
}


def _execute_service(
    db: Session,
    operation: Callable[[], Any],
    *,
    commit: bool = False,
) -> Any:
    """
    Execute a commerce service operation.

    Mutations commit exactly once at the API boundary.
    Any failure rolls back the current transaction.
    """

    try:
        result = operation()

        if commit:
            db.commit()

        return result

    except CommerceRuleViolation as exc:
        db.rollback()

        http_status = (
            status.HTTP_404_NOT_FOUND
            if exc.code in NOT_FOUND_CODES
            else status.HTTP_409_CONFLICT
        )

        raise HTTPException(
            status_code=http_status,
            detail={
                "code": exc.code,
                "message": exc.message,
            },
        ) from exc

    except Exception:
        db.rollback()
        raise


@router.get("/cart")
def get_cart(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """View the authenticated user's active cart."""

    return _execute_service(
        db,
        lambda: view_cart_service(db, user),
    )


@router.post("/cart/items")
def add_cart_item(
    payload: CartItemAddRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add a dish to the active cart."""

    return _execute_service(
        db,
        lambda: add_to_cart_service(
            db,
            user,
            dish_id=payload.dish_id,
            quantity=payload.quantity,
        ),
        commit=True,
    )


@router.patch("/cart/items/{dish_id}")
def update_cart_item(
    dish_id: str,
    payload: CartQuantityUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Set the quantity of a dish in the active cart."""

    return _execute_service(
        db,
        lambda: update_cart_quantity_service(
            db,
            user,
            dish_id=dish_id,
            quantity=payload.quantity,
        ),
        commit=True,
    )


@router.delete("/cart/items/{dish_id}")
def remove_cart_item(
    dish_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove one dish from the active cart."""

    return _execute_service(
        db,
        lambda: remove_from_cart_service(
            db,
            user,
            dish_id=dish_id,
        ),
        commit=True,
    )


@router.delete("/cart")
def delete_cart(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Clear all items from the active cart."""

    return _execute_service(
        db,
        lambda: clear_cart_service(db, user),
        commit=True,
    )


@router.post("/checkout/preview")
def checkout_preview(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Validate the cart and create a short-lived confirmation.

    This does not place an order.
    """

    return _execute_service(
        db,
        lambda: preview_order_service(db, user),
        commit=True,
    )


@router.post(
    "/orders",
    status_code=status.HTTP_201_CREATED,
)
def place_order(
    payload: OrderPlacementRequest,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Place an order using an explicit confirmation ID."""

    result = _execute_service(
        db,
        lambda: place_order_service(
            db,
            user,
            confirmation_id=payload.confirmation_id,
            high_value_acknowledged=payload.high_value_acknowledged,
        ),
        commit=True,
    )

    # A retry returns the existing order instead of creating another.
    if result.get("status") == "AWAITING_ADDITIONAL_CONFIRMATION":
        response.status_code = status.HTTP_202_ACCEPTED

    elif result.get("idempotent_replay"):
        response.status_code = status.HTTP_200_OK

    return result

@router.get("/orders")
def list_orders(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List orders belonging to the authenticated user, newest first."""
    from sqlalchemy import select
    from twiggy_genie.models.commerce import Order

    orders = db.scalars(
        select(Order)
        .where(Order.user_id == user.id)
        .order_by(Order.created_at.desc())
        .limit(20)
    ).all()
    return {
        "orders": [
            {
                "id": str(o.id),
                "restaurant_id": o.restaurant_id,
                "status": o.status,
                "total_paise": o.total_paise,
                "total_rupees": round(o.total_paise / 100, 2),
                "created_at": o.created_at.isoformat() if o.created_at else None,
            }
            for o in orders
        ]
    }


@router.get("/orders/{order_id}")
def get_order(
    order_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Track an order belonging to the authenticated user."""

    return _execute_service(
        db,
        lambda: track_order_service(
            db,
            user,
            order_id=order_id,
        ),
    )


@router.post("/orders/{order_id}/cancel")
def cancel_order(
    order_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancel an eligible order belonging to the authenticated user."""

    return _execute_service(
        db,
        lambda: cancel_order_service(
            db,
            user,
            order_id=order_id,
        ),
        commit=True,
    )