
from uuid import UUID
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from twiggy_genie.api.dependencies import get_current_user
from twiggy_genie.db.session import get_db

from twiggy_genie.models import (
    User,
    UserAddress,
    UserAllergen,
)

from twiggy_genie.schemas.auth import (
    AddressInput,
    ProfileUpdateRequest,
)


router = APIRouter(
    prefix="/api/me",
    tags=["User Profile"],
)


def serialize_user(user: User) -> dict:

    profile = user.profile

    if profile is None:
        raise HTTPException(
            status_code=409,
            detail="User profile is unavailable.",
        )

    return {
        "id": str(user.id),
        "email": user.email,
        "is_evaluation_user": user.is_evaluation_user,
        "is_active": user.is_active,
        "profile": {
            "diet": profile.diet,
            "city": profile.city,
            "budget": profile.default_budget_paise // 100,
            "allergens": sorted(
                item.allergen for item in user.allergens
            ),
        },
        "addresses": [
            {
                "id": str(address.id),
                "label": address.label,
                "address_line": address.address_line,
                "city": address.city,
                "state": address.state,
                "postal_code": address.postal_code,
                "latitude": (
                    float(address.latitude)
                    if address.latitude is not None
                    else None
                ),
                "longitude": (
                    float(address.longitude)
                    if address.longitude is not None
                    else None
                ),
                "is_default": address.is_default,
            }
            for address in user.addresses
        ],
    }


@router.get("")
def get_profile(
    user: User = Depends(get_current_user),
):
    """Return the authenticated user's profile."""

    return serialize_user(user)


@router.patch("/profile")
def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update profile preferences without changing user identity."""

    if user.profile is None:
        raise HTTPException(
            status_code=409,
            detail="User profile is unavailable.",
        )

    fields = payload.model_fields_set

    if "diet" in fields and payload.diet is None:
        raise HTTPException(422, "Diet cannot be null.")

    if "city" in fields and payload.city is None:
        raise HTTPException(422, "City cannot be null.")

    if "budget" in fields and payload.budget is None:
        raise HTTPException(422, "Budget cannot be null.")

    if "allergens" in fields and payload.allergens is None:
        raise HTTPException(422, "Allergens cannot be null.")

    if payload.diet is not None:
        user.profile.diet = payload.diet

    if payload.city is not None:
        user.profile.city = payload.city

    if payload.budget is not None:
        user.profile.default_budget_paise = payload.budget * 100

    if payload.allergens is not None:
        user.allergens = [
            UserAllergen(allergen=name)
            for name in payload.allergens
        ]

    db.commit()
    db.refresh(user)

    return serialize_user(user)


@router.post(
    "/addresses",
    status_code=status.HTTP_201_CREATED,
)
def create_address(
    payload: AddressInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add a delivery address to the authenticated user's account."""

    is_first_address = len(user.addresses) == 0

    address = UserAddress(
        user_id=user.id,
        label=payload.label,
        address_line=payload.address_line,
        city=payload.city,
        state=payload.state,
        postal_code=payload.postal_code,
        latitude=(
            Decimal(str(payload.latitude))
            if payload.latitude is not None
            else None
        ),
        longitude=(
            Decimal(str(payload.longitude))
            if payload.longitude is not None
            else None
        ),
        is_default=is_first_address,
    )

    db.add(address)
    db.commit()
    db.refresh(address)

    return {
        "id": str(address.id),
        "label": address.label,
        "address_line": address.address_line,
        "city": address.city,
        "state": address.state,
        "postal_code": address.postal_code,
        "is_default": address.is_default,
    }


@router.patch("/addresses/{address_id}/default")
def set_default_address(
    address_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change the default address without affecting another user."""

    try:
        parsed_address_id = UUID(address_id)
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail="Invalid address ID.",
        )

    address = db.get(UserAddress, parsed_address_id)

    if address is None or address.user_id != user.id:
        raise HTTPException(
            status_code=404,
            detail="Address not found.",
        )

    # Clear the existing default before setting the new one.
    for existing in user.addresses:
        if existing.is_default:
            existing.is_default = False

    db.flush()

    address.is_default = True

    db.commit()

    return {
        "message": "Default address updated.",
        "address_id": str(address.id),
    }
