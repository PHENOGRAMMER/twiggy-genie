
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from twiggy_genie.api.dependencies import get_current_user
from twiggy_genie.db.session import get_db
from twiggy_genie.models import User
from twiggy_genie.services.catalogue import (
    search_restaurants as search_restaurant_service,
    get_menu as get_menu_service,
)


router = APIRouter(tags=["Restaurant Catalogue"])


@router.get("/api/restaurants")
def search_restaurants(
    query: str | None = Query(default=None, max_length=100),
    dish_query: str | None = Query(default=None, max_length=100),
    cuisine: str | None = Query(default=None, max_length=64),
    veg_only: bool = False,
    min_price: int | None = Query(default=None, ge=0),
    max_price: int | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, ge=1),
    include_closed: bool = False,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Search restaurants using the authenticated user's restrictions."""

    try:
        return search_restaurant_service(
            db=db,
            user=user,
            query=query,
            dish_query=dish_query,
            cuisine=cuisine,
            veg_only=veg_only,
            min_price=min_price,
            max_price=max_price,
            min_rating=min_rating,
            max_eta_minutes=max_eta_minutes,
            include_closed=include_closed,
            limit=limit,
            offset=offset,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc


@router.get("/api/restaurants/{restaurant_id}/menu")
def get_restaurant_menu(
    restaurant_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve the menu filtered by the authenticated user's profile."""

    result = get_menu_service(
        db=db,
        user=user,
        restaurant_id=restaurant_id,
    )

    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Restaurant not found.",
        )

    return result
