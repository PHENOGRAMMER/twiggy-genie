from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID


CONFIRMATION_TTL_SECONDS = 300
HIGH_VALUE_THRESHOLD_PAISE = 200_000


def _normalize(message: str) -> str:
    value = message.casefold().strip()
    value = value.replace("’", "'")
    value = re.sub(r"[^a-z0-9']+", " ", value)
    return " ".join(value.split())


AFFIRMATIVE_REPLIES = {
    "yes",
    "yes please",
    "yes definitely",
    "yeah",
    "yep",
    "y",
    "ok",
    "okay",
    "sure",
    "confirm",
    "confirmed",
    "confirm order",
    "go ahead",
    "proceed",
    "place order",
    "place the order",
    "please place the order",
    "do it",
    "haan",
    "haanji",
    "ha",
    "han",
}

NEGATIVE_REPLIES = {
    "no",
    "no thanks",
    "no thank you",
    "nah",
    "nope",
    "cancel",
    "cancel it",
    "cancel the order",
    "do not place",
    "dont place",
    "nahi",
    "mat karo",
}

CHANGE_PATTERNS = (
    re.compile(r"\b(change|edit|modify|update|alter)\b"),
    re.compile(r"\b(add|remove|replace|swap)\b"),
    re.compile(r"\b(different|instead)\b"),
)


def classify_confirmation_reply(message: str) -> str:
    """
    Classify a confirmation response without an LLM.

    Returns one of:
      CONFIRM
      DECLINE
      CHANGE
      UNCLEAR

    Only exact affirmative phrases can authorize placement.
    """

    normalized = _normalize(message)

    if normalized in AFFIRMATIVE_REPLIES:
        return "CONFIRM"

    if normalized in NEGATIVE_REPLIES:
        return "DECLINE"

    if any(pattern.search(normalized) for pattern in CHANGE_PATTERNS):
        return "CHANGE"

    return "UNCLEAR"


def create_pending_confirmation(
    preview: dict[str, Any],
    *,
    turn_index: int,
    client_message_id: UUID,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Create durable agent state from a valid checkout preview."""

    confirmation_id = preview.get("confirmation_id")
    total_paise = preview.get("total_paise")

    if not confirmation_id:
        raise ValueError("Checkout preview has no confirmation ID.")

    # Validate the ID before persisting it.
    parsed_confirmation_id = UUID(str(confirmation_id))

    if isinstance(total_paise, bool) or not isinstance(total_paise, int):
        raise ValueError("Checkout preview has an invalid total.")

    if total_paise <= 0:
        raise ValueError("Checkout preview total must be positive.")

    if turn_index < 1:
        raise ValueError("A preview must belong to a valid user turn.")

    created_at = now or datetime.now(timezone.utc)

    if created_at.tzinfo is None:
        raise ValueError("The preview timestamp must be timezone-aware.")

    expires_at = created_at + timedelta(
        seconds=CONFIRMATION_TTL_SECONDS
    )

    return {
        "confirmation_id": str(parsed_confirmation_id),
        "total_paise": total_paise,
        "stage": "AWAITING_INITIAL",
        "preview_turn_index": turn_index,
        "preview_client_message_id": str(client_message_id),
        "created_at": created_at.astimezone(timezone.utc).isoformat(),
        "expires_at": expires_at.astimezone(timezone.utc).isoformat(),
    }


def is_confirmation_expired(
    pending: dict[str, Any],
    *,
    now: datetime | None = None,
) -> bool:
    value = pending.get("expires_at")

    if not isinstance(value, str):
        return True

    try:
        expires_at = datetime.fromisoformat(value)
    except ValueError:
        return True

    if expires_at.tzinfo is None:
        return True

    current_time = now or datetime.now(timezone.utc)

    if current_time.tzinfo is None:
        raise ValueError("Current time must be timezone-aware.")

    return current_time >= expires_at


def format_rupees(paise: int) -> str:
    """Format an integer paise amount as Indian rupees."""

    rupees, remainder = divmod(paise, 100)
    return f"₹{rupees:,}.{remainder:02d}"


def format_preview_for_confirmation(
    preview: dict[str, Any],
) -> str:
    """
    Produce a deterministic checkout preview for the user.

    No restaurant description or other free-text catalogue field
    is included in this confirmation message.
    """

    restaurant = preview.get("restaurant")
    if isinstance(restaurant, dict):
        restaurant_name = (
            restaurant.get("name")
            or restaurant.get("restaurant_name")
            or restaurant.get("id")
            or "Selected restaurant"
        )
    elif isinstance(restaurant, str):
        restaurant_name = restaurant
    else:
        restaurant_name = (
            preview.get("restaurant_name")
            or preview.get("restaurant_id")
            or "Selected restaurant"
        )

    lines = [
        f"**Order preview — {restaurant_name}**",
    ]

    items = preview.get("items") or preview.get("line_items") or []

    if isinstance(items, list) and items:
        lines.append("")

        for item in items:
            if not isinstance(item, dict):
                continue

            name = (
                item.get("name")
                or item.get("dish_name")
                or item.get("dish_id")
                or "Item"
            )
            quantity = item.get("quantity", 1)
            line_total = item.get("line_total_paise")

            if isinstance(line_total, int):
                lines.append(
                    f"- {name} × {quantity}: {format_rupees(line_total)}"
                )
            else:
                lines.append(f"- {name} × {quantity}")

    total_paise = preview.get("total_paise")
    if isinstance(total_paise, int):
        lines.extend([
            "",
            f"**Total: {format_rupees(total_paise)}**",
        ])

    address = preview.get("delivery_address")
    if address:
        lines.append(f"Delivery address: {address}")

    eta = (
        preview.get("estimated_delivery_minutes")
        or preview.get("eta_minutes")
    )
    if isinstance(eta, int):
        lines.append(f"Estimated delivery: {eta} minutes")

    lines.extend([
        "",
        "Please review the order details.",
        "Reply **YES** to confirm or **NO** to discard this preview.",
    ])

    requires_second = (
        preview.get("requires_additional_confirmation") is True
        or (
            isinstance(total_paise, int)
            and total_paise > HIGH_VALUE_THRESHOLD_PAISE
        )
    )

    if requires_second:
        lines.append(
            "Because this order exceeds ₹2,000, a separate second "
            "confirmation will be required before placement."
        )

    return "\n".join(lines)