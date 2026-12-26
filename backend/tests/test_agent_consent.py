from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from twiggy_genie.agent.consent import (
    classify_confirmation_reply,
    create_pending_confirmation,
    format_preview_for_confirmation,
    is_confirmation_expired,
)


@pytest.mark.parametrize(
    "message",
    [
        "yes",
        "YES!",
        "Yes please",
        "go ahead",
        "confirm",
        "haan",
        "haanji",
        "okay",
    ],
)
def test_explicit_affirmative_replies(message):
    assert classify_confirmation_reply(message) == "CONFIRM"


@pytest.mark.parametrize(
    "message",
    [
        "no",
        "NO!",
        "no thanks",
        "cancel",
        "do not place",
        "nahi",
        "mat karo",
    ],
)
def test_explicit_negative_replies(message):
    assert classify_confirmation_reply(message) == "DECLINE"


@pytest.mark.parametrize(
    "message",
    [
        "yes, but change the address",
        "add another dish",
        "remove the dessert",
        "I want something different",
    ],
)
def test_mixed_or_modification_replies_are_not_confirmation(message):
    assert classify_confirmation_reply(message) == "CHANGE"


@pytest.mark.parametrize(
    "message",
    [
        "Can you place my order?",
        "I think this looks good",
        "What is the delivery time?",
        "yes, maybe",
        "not yet",
        "",
    ],
)
def test_ambiguous_replies_do_not_authorize_placement(message):
    assert classify_confirmation_reply(message) == "UNCLEAR"


def test_pending_confirmation_records_turn_and_message_identity():
    message_id = uuid4()
    confirmation_id = uuid4()
    now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)

    pending = create_pending_confirmation(
        {
            "confirmation_id": str(confirmation_id),
            "total_paise": 125000,
        },
        turn_index=4,
        client_message_id=message_id,
        now=now,
    )

    assert pending["confirmation_id"] == str(confirmation_id)
    assert pending["total_paise"] == 125000
    assert pending["stage"] == "AWAITING_INITIAL"
    assert pending["preview_turn_index"] == 4
    assert pending["preview_client_message_id"] == str(message_id)
    assert pending["expires_at"] == (
        now + timedelta(minutes=5)
    ).isoformat()


def test_pending_confirmation_rejects_invalid_confirmation_id():
    with pytest.raises(ValueError):
        create_pending_confirmation(
            {
                "confirmation_id": "not-a-uuid",
                "total_paise": 10000,
            },
            turn_index=1,
            client_message_id=uuid4(),
        )


def test_pending_confirmation_rejects_invalid_total():
    with pytest.raises(ValueError):
        create_pending_confirmation(
            {
                "confirmation_id": str(uuid4()),
                "total_paise": "1000",
            },
            turn_index=1,
            client_message_id=uuid4(),
        )


def test_pending_confirmation_expires_after_five_minutes():
    created = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)

    pending = create_pending_confirmation(
        {
            "confirmation_id": str(uuid4()),
            "total_paise": 10000,
        },
        turn_index=1,
        client_message_id=uuid4(),
        now=created,
    )

    assert not is_confirmation_expired(
        pending,
        now=created + timedelta(minutes=4, seconds=59),
    )

    assert is_confirmation_expired(
        pending,
        now=created + timedelta(minutes=5),
    )


def test_invalid_pending_expiry_fails_closed():
    assert is_confirmation_expired({})
    assert is_confirmation_expired({"expires_at": "invalid"})
    assert is_confirmation_expired(
        {"expires_at": "2026-12-24T12:00:00"}
    )


def test_preview_confirmation_includes_essential_order_details():
    message = format_preview_for_confirmation(
        {
            "restaurant": {"name": "Test Restaurant"},
            "items": [
                {
                    "name": "Paneer Tikka",
                    "quantity": 2,
                    "line_total_paise": 50000,
                }
            ],
            "total_paise": 50000,
            "delivery_address": "Test address, Pune",
            "estimated_delivery_minutes": 35,
        }
    )

    assert "Test Restaurant" in message
    assert "Paneer Tikka" in message
    assert "₹500.00" in message
    assert "Test address, Pune" in message
    assert "35 minutes" in message
    assert "Reply **YES**" in message


def test_high_value_preview_explains_second_confirmation():
    message = format_preview_for_confirmation(
        {
            "restaurant": {"name": "Test Restaurant"},
            "total_paise": 250001,
            "requires_additional_confirmation": True,
        }
    )

    assert "₹2,500.01" in message
    assert "separate second confirmation" in message