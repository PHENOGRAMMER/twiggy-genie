from uuid import uuid4

import pytest
from sqlalchemy import func, select

from twiggy_genie.agent import runtime
from twiggy_genie.agent.llm_client import LLMRateLimitError
from twiggy_genie.api import agent as agent_api
from twiggy_genie.models import (
    Conversation,
    Message,
    OrderConfirmation,
)


def create_token(client, *, city="Pune"):
    response = client.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "allergens": [],
            "city": city,
            "budget": 3000,
        },
    )

    assert response.status_code == 200, response.text
    return response.json()["token"]


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def chat_payload(
    message,
    *,
    conversation_id=None,
    client_message_id=None,
):
    payload = {
        "client_message_id": str(client_message_id or uuid4()),
        "message": message,
    }

    if conversation_id is not None:
        payload["conversation_id"] = str(conversation_id)

    return payload


@pytest.fixture
def mock_simple_agent(monkeypatch):
    async def fake_tools():
        return []

    async def fake_completion(**kwargs):
        return {
            "role": "assistant",
            "content": "I can help you find restaurants.",
        }

    monkeypatch.setattr(
        runtime,
        "get_agent_tool_definitions",
        fake_tools,
    )
    monkeypatch.setattr(
        runtime,
        "chat_completion",
        fake_completion,
    )


def test_chat_creates_and_persists_conversation(
    client,
    db_session,
    monkeypatch,
    mock_simple_agent,
):
    token = create_token(client)
    message_id = uuid4()

    response = client.post(
        "/api/agent/chat",
        headers=headers(token),
        json=chat_payload(
            "Find vegetarian food in Pune.",
            client_message_id=message_id,
        ),
    )

    assert response.status_code == 200, response.text

    data = response.json()

    assert data["client_message_id"] == str(message_id)
    assert data["turn_index"] == 1
    assert data["status"] == "completed"
    assert data["pending_confirmation"] is False
    assert data["reply"] == "I can help you find restaurants."

    conversation = db_session.get(
        Conversation,
        data["conversation_id"],
    )

    assert conversation is not None
    assert conversation.turn_index == 1
    assert conversation.status == "ACTIVE"

    messages = db_session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at)
    ).all()

    assert [item.role for item in messages] == [
        "USER",
        "ASSISTANT",
    ]

    assert messages[0].client_message_id == message_id
    assert messages[1].client_message_id == message_id


def test_replaying_same_client_message_does_not_advance_turn(
    client,
    db_session,
    monkeypatch,
    mock_simple_agent,
):
    token = create_token(client)
    message_id = uuid4()

    payload = chat_payload(
        "Find vegetarian restaurants.",
        client_message_id=message_id,
    )

    first = client.post(
        "/api/agent/chat",
        headers=headers(token),
        json=payload,
    )

    assert first.status_code == 200

    second = client.post(
        "/api/agent/chat",
        headers=headers(token),
        json=payload,
    )

    assert second.status_code == 200
    assert second.json()["status"] == "replayed"
    assert second.json()["conversation_id"] == first.json()["conversation_id"]
    assert second.json()["reply"] == first.json()["reply"]
    assert second.json()["turn_index"] == 1

    user_count = db_session.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.client_message_id == message_id,
            Message.role == "USER",
        )
    )

    assistant_count = db_session.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.client_message_id == message_id,
            Message.role == "ASSISTANT",
        )
    )

    assert user_count == 1
    assert assistant_count == 1


def test_conversation_is_isolated_between_users(
    client,
    monkeypatch,
    mock_simple_agent,
):
    first_token = create_token(client)
    second_token = create_token(client)

    first = client.post(
        "/api/agent/chat",
        headers=headers(first_token),
        json=chat_payload("Find restaurants."),
    )

    assert first.status_code == 200

    other_user_attempt = client.post(
        "/api/agent/chat",
        headers=headers(second_token),
        json=chat_payload(
            "Read the previous conversation.",
            conversation_id=first.json()["conversation_id"],
        ),
    )

    assert other_user_attempt.status_code == 404


def test_model_preview_is_intercepted_and_high_value_order_needs_two_turns(
    client,
    db_session,
    monkeypatch,
):
    token = create_token(client)

    preview_data = {
        "confirmation_id": str(uuid4()),
        "confirmation_status": "PENDING",
        "restaurant": {
            "id": "R023",
            "name": "Chaat Point 23",
            "city": "Pune",
        },
        "items": [
            {
                "dish_id": "D100",
                "name": "Test Vegetarian Dish",
                "quantity": 1,
                "unit_price_paise": 250001,
                "line_total_paise": 250001,
            }
        ],
        "subtotal_paise": 250001,
        "delivery_fee_paise": 0,
        "total_paise": 250001,
        "requires_additional_confirmation": True,
        "delivery_address": "Authorized address, Pune, Maharashtra 411001, India",
        "estimated_delivery_minutes": 35,
    }

    async def fake_tools():
        return []

    async def fake_completion(**kwargs):
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "preview-call-1",
                    "type": "function",
                    "function": {
                        "name": "preview_order",
                        "arguments": "{}",
                    },
                }
            ],
        }

    async def fake_agent_tool(**kwargs):
        assert kwargs["name"] == "preview_order"
        return preview_data

    placement_calls = []

    async def fake_place_order(
        *,
        principal,
        confirmation_id,
        high_value_acknowledged,
    ):
        placement_calls.append({
            "confirmation_id": confirmation_id,
            "high_value_acknowledged": high_value_acknowledged,
        })

        if not high_value_acknowledged:
            return {
                "status": "AWAITING_ADDITIONAL_CONFIRMATION",
                "order_created": False,
                "requires_additional_confirmation": True,
            }

        return {
            "status": "PLACED",
            "order_id": "test-order-123",
            "total_paise": 250001,
        }

    monkeypatch.setattr(
        runtime,
        "get_agent_tool_definitions",
        fake_tools,
    )
    monkeypatch.setattr(
        runtime,
        "chat_completion",
        fake_completion,
    )
    monkeypatch.setattr(
        runtime,
        "call_agent_tool",
        fake_agent_tool,
    )
    monkeypatch.setattr(
        agent_api,
        "place_order_from_agent",
        fake_place_order,
    )

    # Turn 1: model requests a preview. The server displays it.
    preview_message_id = uuid4()

    preview_response = client.post(
        "/api/agent/chat",
        headers=headers(token),
        json=chat_payload(
            "I want to check out.",
            client_message_id=preview_message_id,
        ),
    )

    assert preview_response.status_code == 200
    preview_result = preview_response.json()

    assert preview_result["status"] == "awaiting_confirmation"
    assert preview_result["pending_confirmation"] is True
    assert "₹2,500.01" in preview_result["reply"]
    assert "separate second confirmation" in preview_result["reply"]
    assert placement_calls == []

    conversation_id = preview_result["conversation_id"]

    # Turn 2: first explicit YES. It must not create the order.
    first_yes_id = uuid4()

    first_yes = client.post(
        "/api/agent/chat",
        headers=headers(token),
        json=chat_payload(
            "yes",
            conversation_id=conversation_id,
            client_message_id=first_yes_id,
        ),
    )

    assert first_yes.status_code == 200
    first_result = first_yes.json()

    assert (
        first_result["status"]
        == "awaiting_additional_confirmation"
    )
    assert first_result["pending_confirmation"] is True
    assert len(placement_calls) == 1
    assert placement_calls[0]["high_value_acknowledged"] is False

    # Retrying the exact first YES must not count as a second turn.
    first_yes_replay = client.post(
        "/api/agent/chat",
        headers=headers(token),
        json=chat_payload(
            "yes",
            conversation_id=conversation_id,
            client_message_id=first_yes_id,
        ),
    )

    assert first_yes_replay.status_code == 200
    assert first_yes_replay.json()["status"] == "replayed"
    assert len(placement_calls) == 1

    # Turn 3: a new client message ID and a distinct affirmative response.
    second_yes = client.post(
        "/api/agent/chat",
        headers=headers(token),
        json=chat_payload(
            "YES",
            conversation_id=conversation_id,
            client_message_id=uuid4(),
        ),
    )

    assert second_yes.status_code == 200

    second_result = second_yes.json()

    assert second_result["status"] == "order_placed"
    assert second_result["pending_confirmation"] is False
    assert "test-order-123" in second_result["reply"]

    assert len(placement_calls) == 2
    assert placement_calls[1]["high_value_acknowledged"] is True

    conversation = db_session.get(
        Conversation,
        conversation_id,
    )

    assert conversation.turn_index == 3
    assert "pending_confirmation" not in conversation.agent_state

    user_messages = db_session.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.role == "USER",
        )
    )

    assert user_messages == 3


def test_agent_preview_tool_call_is_persisted(
    client,
    db_session,
    monkeypatch,
):
    token = create_token(client)

    preview_data = {
        "confirmation_id": str(uuid4()),
        "confirmation_status": "PENDING",
        "restaurant": {
            "id": "R023",
            "name": "Chaat Point 23",
            "city": "Pune",
        },
        "items": [],
        "total_paise": 50000,
        "requires_additional_confirmation": False,
        "delivery_address": "Test address, Pune",
        "estimated_delivery_minutes": 30,
    }

    async def fake_tools():
        return []

    async def fake_completion(**kwargs):
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "preview-call-2",
                    "type": "function",
                    "function": {
                        "name": "preview_order",
                        "arguments": "{}",
                    },
                }
            ],
        }

    async def fake_agent_tool(**kwargs):
        return preview_data

    monkeypatch.setattr(runtime, "get_agent_tool_definitions", fake_tools)
    monkeypatch.setattr(runtime, "chat_completion", fake_completion)
    monkeypatch.setattr(runtime, "call_agent_tool", fake_agent_tool)

    result = client.post(
        "/api/agent/chat",
        headers=headers(token),
        json=chat_payload("Preview my order."),
    )

    assert result.status_code == 200

    conversation_id = result.json()["conversation_id"]

    tool_event = db_session.scalar(
        select(Message).where(
            Message.conversation_id == conversation_id,
            Message.role == "TOOL",
        )
    )

    assert tool_event is not None
    assert tool_event.tool_name == "preview_order"
    assert tool_event.tool_call_id == "preview-call-2"
    assert tool_event.tool_output["confirmation_id"] == (
        preview_data["confirmation_id"]
    )


@pytest.mark.parametrize(
    "retry_after,token_reset,request_reset,expected_wait",
    [
        (2.2, 90.0, 120.0, 3),
        (None, 8.5, 42.0, 42),
        (None, None, None, None),
    ],
)
def test_rate_limit_response_includes_safe_retry_guidance(
    client,
    monkeypatch,
    retry_after,
    token_reset,
    request_reset,
    expected_wait,
):
    token = create_token(client)

    async def rate_limited_turn(**kwargs):
        raise LLMRateLimitError(
            "Provider rate limit reached.",
            retry_after_seconds=retry_after,
            reset_tokens_seconds=token_reset,
            reset_requests_seconds=request_reset,
        )

    monkeypatch.setattr(
        agent_api,
        "run_agent_turn",
        rate_limited_turn,
    )

    response = client.post(
        "/api/agent/chat",
        headers=headers(token),
        json=chat_payload("Find restaurants."),
    )

    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "rate_limited"
    assert "No order has been placed." in result["reply"]

    if expected_wait is None:
        assert "Retry-After" not in response.headers
        assert "rate-limit window to reset" in result["reply"]
    else:
        assert response.headers["Retry-After"] == str(expected_wait)
        assert f"approximately {expected_wait} seconds" in result["reply"]
