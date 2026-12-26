from __future__ import annotations

import asyncio
import json
import logging
import math
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from twiggy_genie.agent.consent import (
    HIGH_VALUE_THRESHOLD_PAISE,
    classify_confirmation_reply,
    format_rupees,
    is_confirmation_expired,
)
from twiggy_genie.agent.llm_client import (
    LLMNotConfigured,
    LLMProviderError,
    LLMRateLimitError,
)
from twiggy_genie.agent.runtime import (
    reset_agent_event_sink,
    run_agent_turn,
    set_agent_event_sink,
)
from twiggy_genie.agent.tool_bridge import place_order_from_agent
from twiggy_genie.api.dependencies import get_current_token
from twiggy_genie.db.session import get_db
from twiggy_genie.mcp.auth import MCPPrincipal
from twiggy_genie.models import (
    ApiToken,
    Conversation,
    Message,
    OrderConfirmation,
)
from twiggy_genie.schemas.agent import (
    AgentChatRequest,
    AgentChatResponse,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/agent",
    tags=["Genie Agent"],
)


def _response(
    *,
    conversation: Conversation,
    client_message_id: UUID,
    reply: str,
    status: str,
    pending: dict[str, Any] | None,
    turn_index: int | None = None,
) -> AgentChatResponse:
    return AgentChatResponse(
        conversation_id=conversation.id,
        client_message_id=client_message_id,
        turn_index=(
            conversation.turn_index
            if turn_index is None
            else turn_index
        ),
        reply=reply,
        status=status,
        pending_confirmation=pending is not None,
    )


def _invalidate_checkout_confirmation(
    db: Session,
    *,
    user_id: UUID,
    pending: dict[str, Any],
) -> None:
    """Invalidate a pending checkout when the user declines or edits it."""

    try:
        confirmation_id = UUID(
            str(pending["confirmation_id"])
        )
    except (KeyError, ValueError, TypeError):
        return

    confirmation = db.scalar(
        select(OrderConfirmation)
        .where(
            OrderConfirmation.id == confirmation_id,
            OrderConfirmation.user_id == user_id,
            OrderConfirmation.status == "PENDING",
        )
        .with_for_update()
    )

    if confirmation is not None:
        confirmation.status = "INVALIDATED"
        confirmation.invalidated_at = datetime.now(timezone.utc)
        db.commit()


def _order_placed_reply(result: dict[str, Any]) -> str:
    if result.get("status") != "PLACED":
        return (
            "The order has not been placed. "
            "Please review the cart and try checkout again."
        )

    order_id = result.get("order_id", "Unavailable")
    total_paise = result.get("total_paise")

    lines = [
        "Your order has been placed successfully.",
        f"Order ID: {order_id}",
    ]

    if isinstance(total_paise, int):
        lines.append(f"Total: {format_rupees(total_paise)}")

    return "\n".join(lines)


async def _handle_pending_confirmation(
    *,
    db: Session,
    pending: dict[str, Any],
    user_id: UUID,
    principal: MCPPrincipal,
    message: str,
    client_message_id: UUID,
    turn_index: int,
) -> tuple[
    bool,
    str | None,
    str | None,
    dict[str, Any] | None,
]:
    """
    Process a pending confirmation without consulting the LLM.

    Returns:
      handled, reply, status, updated_pending

    A CHANGE result clears the old pending confirmation and allows
    the ordinary agent to handle the new request.
    """

    if is_confirmation_expired(pending):
        _invalidate_checkout_confirmation(
            db,
            user_id=user_id,
            pending=pending,
        )

        return (
            True,
            (
                "This checkout preview has expired. "
                "Your cart has not been ordered. Please preview checkout again."
            ),
            "confirmation_expired",
            None,
        )

    classification = classify_confirmation_reply(message)

    if classification == "DECLINE":
        _invalidate_checkout_confirmation(
            db,
            user_id=user_id,
            pending=pending,
        )

        return (
            True,
            "Understood. No order has been placed.",
            "confirmation_declined",
            None,
        )

    if classification == "CHANGE":
        _invalidate_checkout_confirmation(
            db,
            user_id=user_id,
            pending=pending,
        )

        return (
            False,
            None,
            None,
            None,
        )

    if classification == "UNCLEAR":
        return (
            True,
            (
                "Please reply clearly with YES to confirm or NO to decline. "
                "No order has been placed."
            ),
            "awaiting_confirmation",
            pending,
        )

    stage = pending.get("stage")
    confirmation_id = pending.get("confirmation_id")
    total_paise = pending.get("total_paise")

    if not isinstance(confirmation_id, str):
        return (
            True,
            "The checkout confirmation is invalid. Please preview checkout again.",
            "confirmation_invalid",
            None,
        )

    if (
        isinstance(total_paise, bool)
        or not isinstance(total_paise, int)
        or total_paise <= 0
    ):
        return (
            True,
            "The checkout total is invalid. Please preview checkout again.",
            "confirmation_invalid",
            None,
        )

    if stage == "AWAITING_INITIAL":
        result = await place_order_from_agent(
            principal=principal,
            confirmation_id=confirmation_id,
            high_value_acknowledged=False,
        )

        if result.get("status") == "AWAITING_ADDITIONAL_CONFIRMATION":
            updated = dict(pending)
            updated["stage"] = "AWAITING_ADDITIONAL"
            updated["initial_confirmation_turn_index"] = turn_index
            updated["initial_confirmation_client_message_id"] = (
                str(client_message_id)
            )

            return (
                True,
                (
                    f"You confirmed the order total of "
                    f"{format_rupees(total_paise)}. "
                    "Because it exceeds ₹2,000, I need one separate "
                    "confirmation before placing it. "
                    "Reply YES to place this high-value order or NO to stop."
                ),
                "awaiting_additional_confirmation",
                updated,
            )

        if result.get("status") == "PLACED":
            return (
                True,
                _order_placed_reply(result),
                "order_placed",
                None,
            )

        return (
            True,
            (
                "I could not place the order. "
                "The order has not been confirmed as placed. "
                "Please review checkout and try again."
            ),
            "order_error",
            pending,
        )

    if stage == "AWAITING_ADDITIONAL":
        initial_turn = pending.get(
            "initial_confirmation_turn_index"
        )
        initial_message_id = pending.get(
            "initial_confirmation_client_message_id"
        )

        # A separate human response must arrive in a later turn.
        if (
            not isinstance(initial_turn, int)
            or turn_index <= initial_turn
            or str(client_message_id) == initial_message_id
        ):
            return (
                True,
                (
                    "Please send a new, separate YES message to confirm "
                    "this high-value order. No order has been placed."
                ),
                "awaiting_additional_confirmation",
                pending,
            )

        result = await place_order_from_agent(
            principal=principal,
            confirmation_id=confirmation_id,
            high_value_acknowledged=True,
        )

        if result.get("status") == "PLACED":
            return (
                True,
                _order_placed_reply(result),
                "order_placed",
                None,
            )

        return (
            True,
            (
                "I could not complete the additional confirmation. "
                "The order has not been confirmed as placed."
            ),
            "order_error",
            pending,
        )

    return (
        True,
        "The confirmation state is invalid. Please preview checkout again.",
        "confirmation_invalid",
        None,
    )


def _finish_turn(
    db: Session,
    *,
    conversation_id: UUID,
    user_id: UUID,
    client_message_id: UUID,
    turn_index: int,
    reply: str,
    pending: dict[str, Any] | None,
) -> Conversation:
    """Persist the assistant response and release the active-turn lock."""

    conversation = db.scalar(
        select(Conversation)
        .where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
        )
        .with_for_update()
    )

    if conversation is None:
        raise RuntimeError("Conversation disappeared during processing.")

    state = dict(conversation.agent_state or {})
    active = state.get("active_turn")

    if (
        isinstance(active, dict)
        and active.get("client_message_id") == str(client_message_id)
    ):
        state.pop("active_turn", None)

    if pending is None:
        state.pop("pending_confirmation", None)
    else:
        state["pending_confirmation"] = pending

    conversation.agent_state = state

    db.add(
        Message(
            conversation_id=conversation_id,
            client_message_id=client_message_id,
            role="ASSISTANT",
            content=reply,
        )
    )

    db.commit()
    db.refresh(conversation)

    return conversation



def _sse_event(event_name: str, payload: dict[str, Any]) -> str:
    data = json.dumps(payload, ensure_ascii=False, default=str)
    return f"event: {event_name}\ndata: {data}\n\n"


@router.post("/chat/stream")
async def chat_stream(
    payload: AgentChatRequest,
    token: ApiToken = Depends(get_current_token),
    db: Session = Depends(get_db),
):
    """Stream real MCP tool lifecycle events and the completed agent reply."""

    async def event_stream():
        events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        sink_token = set_agent_event_sink(events.put_nowait)
        task = asyncio.create_task(chat(payload, Response(), token, db))

        try:
            yield _sse_event("connected", {"status": "connected"})

            while not task.done():
                try:
                    event = await asyncio.wait_for(events.get(), timeout=0.5)
                    event_name = str(event.get("event", "activity"))
                    yield _sse_event(event_name, event)
                except asyncio.TimeoutError:
                    # Keep intermediaries from closing an otherwise active stream.
                    yield ": keep-alive\n\n"

            while not events.empty():
                event = events.get_nowait()
                event_name = str(event.get("event", "activity"))
                yield _sse_event(event_name, event)

            try:
                result = await task
            except HTTPException as exc:
                yield _sse_event("stream_error", {
                    "status_code": exc.status_code,
                    "detail": exc.detail,
                })
            except Exception:
                logger.exception("Streaming agent request failed.")
                yield _sse_event("stream_error", {
                    "status_code": 500,
                    "detail": "The agent request failed. Please try again.",
                })
            else:
                yield _sse_event("assistant_final", result.model_dump(mode="json"))
                yield _sse_event("done", {"status": "complete"})

        except asyncio.CancelledError:
            # Let the accepted turn finish and persist if the browser disconnects.
            try:
                await asyncio.shield(task)
            except Exception:
                logger.exception("Agent task failed after the client disconnected.")
            raise
        finally:
            reset_agent_event_sink(sink_token)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )

@router.post(
    "/chat",
    response_model=AgentChatResponse,
)
async def chat(
    payload: AgentChatRequest,
    response: Response,
    token: ApiToken = Depends(get_current_token),
    db: Session = Depends(get_db),
):
    """
    Send one message to Twiggy Genie.

    Conversations and idempotency keys are scoped to the authenticated
    user. Replaying a completed client message returns its saved answer.
    """

    user_id = token.user_id
    client_message_id = payload.client_message_id

    # First check whether this exact client message has already arrived.
    duplicate = db.scalar(
        select(Message)
        .where(
            Message.role == "USER",
            Message.client_message_id == client_message_id,
        )
    )

    if duplicate is not None:
        conversation = db.get(
            Conversation,
            duplicate.conversation_id,
        )

        if conversation is None or conversation.user_id != user_id:
            raise HTTPException(
                status_code=409,
                detail="This client message ID cannot be reused.",
            )

        if (
            payload.conversation_id is not None
            and payload.conversation_id != conversation.id
        ):
            raise HTTPException(
                status_code=409,
                detail="The client message ID belongs to another conversation.",
            )

        if duplicate.content != payload.message:
            raise HTTPException(
                status_code=409,
                detail="The client message ID was already used with different content.",
            )

        saved_assistant = db.scalar(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.role == "ASSISTANT",
                Message.client_message_id == client_message_id,
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )

        if saved_assistant is not None:
            pending = (conversation.agent_state or {}).get(
                "pending_confirmation"
            )

            return _response(
                conversation=conversation,
                client_message_id=client_message_id,
                reply=saved_assistant.content or "",
                status="replayed",
                pending=pending,
            )

        state = dict(conversation.agent_state or {})
        active = state.get("active_turn")

        if isinstance(active, dict):
            if active.get("client_message_id") != str(client_message_id):
                raise HTTPException(
                    status_code=409,
                    detail="Another message is currently being processed.",
                )

            response.status_code = 202

            return _response(
                conversation=conversation,
                client_message_id=client_message_id,
                reply="Your previous message is still being processed.",
                status="processing",
                pending=state.get("pending_confirmation"),
            )

        # Resume a previously interrupted request without increasing
        # turn_index or creating another USER message.
        turn_index = conversation.turn_index
        state["active_turn"] = {
            "client_message_id": str(client_message_id),
            "turn_index": turn_index,
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
        conversation.agent_state = state
        db.commit()

    else:
        if payload.conversation_id is None:
            conversation = Conversation(
                user_id=user_id,
                title=payload.message[:197],
                status="ACTIVE",
                turn_index=0,
                agent_state={},
            )
            db.add(conversation)
            db.flush()

        else:
            conversation = db.scalar(
                select(Conversation)
                .where(
                    Conversation.id == payload.conversation_id,
                    Conversation.user_id == user_id,
                )
                .with_for_update()
            )

            if conversation is None:
                raise HTTPException(
                    status_code=404,
                    detail="Conversation not found.",
                )

        if conversation.status != "ACTIVE":
            raise HTTPException(
                status_code=409,
                detail="This conversation is closed.",
            )

        state = dict(conversation.agent_state or {})

        if state.get("active_turn") is not None:
            raise HTTPException(
                status_code=409,
                detail="Another message is currently being processed.",
            )

        conversation.turn_index += 1
        turn_index = conversation.turn_index

        state["active_turn"] = {
            "client_message_id": str(client_message_id),
            "turn_index": turn_index,
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
        conversation.agent_state = state

        db.add(
            Message(
                conversation_id=conversation.id,
                client_message_id=client_message_id,
                role="USER",
                content=payload.message,
            )
        )

        try:
            db.commit()

        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="The client message ID has already been used.",
            ) from exc

    conversation_id = conversation.id

    principal = MCPPrincipal(
        user_id=token.user_id,
        token_id=token.id,
    )

    state = dict(conversation.agent_state or {})
    pending = state.get("pending_confirmation")
    pending_for_final: dict[str, Any] | None = (
        pending if isinstance(pending, dict) else None
    )

    try:
        if pending_for_final is not None:
            (
                handled,
                pending_reply,
                pending_status,
                updated_pending,
            ) = await _handle_pending_confirmation(
                db=db,
                pending=pending_for_final,
                user_id=user_id,
                principal=principal,
                message=payload.message,
                client_message_id=client_message_id,
                turn_index=turn_index,
            )

            pending_for_final = updated_pending

            if handled:
                reply_text = pending_reply or ""
                result_status = pending_status or "completed"

            else:
                result = await run_agent_turn(
                    db=db,
                    conversation_id=conversation_id,
                    client_message_id=client_message_id,
                    turn_index=turn_index,
                    user_message=payload.message,
                    principal=principal,
                )

                reply_text = result.reply
                result_status = result.status
                pending_for_final = result.pending_confirmation

        else:
            result = await run_agent_turn(
                db=db,
                conversation_id=conversation_id,
                client_message_id=client_message_id,
                turn_index=turn_index,
                user_message=payload.message,
                principal=principal,
            )

            reply_text = result.reply
            result_status = result.status
            pending_for_final = result.pending_confirmation

    except LLMNotConfigured:
        reply_text = (
            "Twiggy Genie's AI provider is not configured yet. "
            "Please configure the LLM endpoint and model before chatting. "
            "No order has been placed."
        )
        result_status = "configuration_error"

    except LLMRateLimitError as exc:
        logger.warning(
            "LLM provider rate limit reached. "
            "Retry-After=%s, token reset=%s, request reset=%s",
            exc.retry_after_seconds,
            exc.reset_tokens_seconds,
            exc.reset_requests_seconds,
        )

        wait_seconds = exc.retry_after_seconds

        if wait_seconds is None:
            reset_windows = [
                value
                for value in (
                    exc.reset_tokens_seconds,
                    exc.reset_requests_seconds,
                )
                if value is not None
            ]

            if reset_windows:
                wait_seconds = max(reset_windows)

        if wait_seconds is not None:
            wait_seconds = max(1, math.ceil(wait_seconds))
            response.headers["Retry-After"] = str(wait_seconds)

            reply_text = (
                "The AI service has temporarily reached its usage limit. "
                f"Please try again in approximately {wait_seconds} seconds. "
                "Your cart and order data have not been lost. "
                "No order has been placed."
            )
        else:
            reply_text = (
                "The AI service has temporarily reached its usage limit. "
                "Please wait for the provider's rate-limit window to reset "
                "before trying again. No order has been placed."
            )

        result_status = "rate_limited"

    except LLMProviderError:
        logger.exception("LLM provider request failed.")

        reply_text = (
            "The AI service is temporarily unavailable. "
            "No order has been placed. Please try again in a new message."
        )
        result_status = "provider_error"

    except Exception:
        logger.exception(
            "Agent turn failed for conversation %s",
            conversation_id,
        )

        reply_text = (
            "I couldn't safely complete that request. "
            "Please check your cart before continuing. "
            "No order is being reported as placed."
        )
        result_status = "agent_error"

    conversation = _finish_turn(
        db,
        conversation_id=conversation_id,
        user_id=user_id,
        client_message_id=client_message_id,
        turn_index=turn_index,
        reply=reply_text,
        pending=pending_for_final,
    )

    return _response(
        conversation=conversation,
        client_message_id=client_message_id,
        reply=reply_text,
        status=result_status,
        pending=pending_for_final,
        turn_index=turn_index,
    )
