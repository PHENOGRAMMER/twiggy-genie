
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from twiggy_genie.models import User, UserAddress


CITY_REFERENCE_COORDINATES = {
    "Bengaluru": (Decimal("12.9716"), Decimal("77.5946")),
    "Mumbai": (Decimal("19.0760"), Decimal("72.8777")),
    "Delhi": (Decimal("28.6139"), Decimal("77.2090")),
    "Hyderabad": (Decimal("17.3850"), Decimal("78.4867")),
    "Chennai": (Decimal("13.0827"), Decimal("80.2707")),
    "Pune": (Decimal("18.5204"), Decimal("73.8567")),
}


@dataclass(frozen=True)
class DeliveryLocation:
    city: str
    latitude: Decimal
    longitude: Decimal
    source: str


def resolve_delivery_location(
    db: Session,
    user: User,
) -> DeliveryLocation:
    """Resolve coordinates for the authenticated user's delivery area."""

    if user.profile is None:
        raise ValueError("User profile is unavailable.")

    address = db.scalar(
        select(UserAddress).where(
            UserAddress.user_id == user.id,
            UserAddress.is_default.is_(True),
        )
    )

    if address is not None:
        if (
            address.latitude is not None
            and address.longitude is not None
        ):
            return DeliveryLocation(
                city=address.city,
                latitude=Decimal(str(address.latitude)),
                longitude=Decimal(str(address.longitude)),
                source="saved_address",
            )

        city = address.city
    else:
        city = user.profile.city

    coordinates = CITY_REFERENCE_COORDINATES.get(city)

    if coordinates is None:
        raise ValueError(
            f"No delivery reference coordinates configured for {city}."
        )

    return DeliveryLocation(
        city=city,
        latitude=coordinates[0],
        longitude=coordinates[1],
        source="city_reference",
    )
