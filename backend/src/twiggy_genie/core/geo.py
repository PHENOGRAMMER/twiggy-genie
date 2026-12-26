
from __future__ import annotations

import math
from decimal import Decimal


EARTH_RADIUS_KM = 6371.0088

DEFAULT_DELIVERY_SPEED_KMH = 20.0


def validate_coordinates(
    latitude: float,
    longitude: float,
) -> None:
    """Validate latitude and longitude."""

    if not -90 <= latitude <= 90:
        raise ValueError("Latitude must be between -90 and 90.")

    if not -180 <= longitude <= 180:
        raise ValueError("Longitude must be between -180 and 180.")


def haversine_distance_km(
    origin_latitude: float | Decimal,
    origin_longitude: float | Decimal,
    destination_latitude: float | Decimal,
    destination_longitude: float | Decimal,
) -> float:
    """Calculate great-circle distance between two coordinates."""

    lat1 = math.radians(float(origin_latitude))
    lon1 = math.radians(float(origin_longitude))

    lat2 = math.radians(float(destination_latitude))
    lon2 = math.radians(float(destination_longitude))

    validate_coordinates(
        float(origin_latitude),
        float(origin_longitude),
    )

    validate_coordinates(
        float(destination_latitude),
        float(destination_longitude),
    )

    delta_lat = lat2 - lat1
    delta_lon = lon2 - lon1

    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1)
        * math.cos(lat2)
        * math.sin(delta_lon / 2) ** 2
    )

    # Protect against floating-point rounding outside [0, 1].
    a = min(1.0, max(0.0, a))

    angular_distance = 2 * math.atan2(
        math.sqrt(a),
        math.sqrt(1 - a),
    )

    return EARTH_RADIUS_KM * angular_distance


def estimate_travel_minutes(
    distance_km: float,
    speed_kmh: float = DEFAULT_DELIVERY_SPEED_KMH,
) -> int:
    """Estimate travel duration and round up to whole minutes."""

    if not math.isfinite(distance_km) or distance_km < 0:
        raise ValueError("Distance must be a finite non-negative number.")

    if not math.isfinite(speed_kmh) or speed_kmh <= 0:
        raise ValueError("Delivery speed must be positive and finite.")

    if distance_km == 0:
        return 0

    minutes = (distance_km / speed_kmh) * 60

    return math.ceil(minutes)


def calculate_delivery_eta(
    prep_minutes: int,
    distance_km: float,
    speed_kmh: float = DEFAULT_DELIVERY_SPEED_KMH,
) -> int:
    """Calculate total delivery ETA in whole minutes."""

    if isinstance(prep_minutes, bool) or prep_minutes <= 0:
        raise ValueError("Preparation time must be positive.")

    travel_minutes = estimate_travel_minutes(
        distance_km=distance_km,
        speed_kmh=speed_kmh,
    )

    return prep_minutes + travel_minutes


def calculate_restaurant_eta(
    *,
    prep_minutes: int,
    restaurant_latitude: float | Decimal,
    restaurant_longitude: float | Decimal,
    delivery_latitude: float | Decimal,
    delivery_longitude: float | Decimal,
    speed_kmh: float = DEFAULT_DELIVERY_SPEED_KMH,
) -> dict[str, float | int]:
    """Calculate distance and ETA for a restaurant delivery."""

    distance = haversine_distance_km(
        restaurant_latitude,
        restaurant_longitude,
        delivery_latitude,
        delivery_longitude,
    )

    travel_minutes = estimate_travel_minutes(
        distance,
        speed_kmh,
    )

    total_eta = calculate_delivery_eta(
        prep_minutes,
        distance,
        speed_kmh,
    )

    return {
        "distance_km": round(distance, 2),
        "prep_minutes": prep_minutes,
        "travel_minutes": travel_minutes,
        "eta_minutes": total_eta,
    }
