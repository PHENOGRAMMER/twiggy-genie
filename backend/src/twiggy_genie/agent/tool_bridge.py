from __future__ import annotations

import json
import logging
import re
from typing import Any

from twiggy_genie.mcp.auth import (
    MCPPrincipal,
    current_mcp_principal,
)
from twiggy_genie.mcp.server import mcp_server


logger = logging.getLogger(__name__)


# place_order is deliberately excluded.
# The server-side consent handler will own order placement.
AGENT_TOOL_NAMES = frozenset({
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "track_order",
    "cancel_order",
})


CANCEL_INTENT_PATTERNS = [
    re.compile(
        r"^\s*(?:please\s+)?cancel"
        r"(?:\s+(?:my|the|this|that))?"
        r"(?:\s+order)?"
        r"(?:\s+[0-9a-f-]{8,36})?"
        r"\s*[.!]*\s*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*i\s+(?:want|would\s+like)\s+to\s+cancel"
        r"(?:\s+(?:my|the|this|that)\s+order)?"
        r"\s*[.!]*\s*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:radd\s+kar\s+do|radd\s+karo)"
        r"\s*[.!]*\s*$",
        re.IGNORECASE,
    ),
]


def has_explicit_cancel_intent(message: str) -> bool:
    """Accept only a direct cancellation request in the current turn."""

    return any(
        pattern.fullmatch(message)
        for pattern in CANCEL_INTENT_PATTERNS
    )


def _schema_dict(tool: Any) -> dict[str, Any]:
    """Read an MCP tool schema using its serialized field aliases."""

    if hasattr(tool, "model_dump"):
        data = tool.model_dump(
            mode="json",
            by_alias=True,
        )
    elif isinstance(tool, dict):
        data = tool
    else:
        raise TypeError("Unexpected MCP tool definition.")

    return data


async def get_agent_tool_definitions() -> list[dict[str, Any]]:
    """
    Convert the permitted MCP tools into OpenAI function-tool format.

    The MCP server continues to publish all eight challenge tools.
    """

    registered_tools = await mcp_server.list_tools()
    definitions: list[dict[str, Any]] = []

    for tool in registered_tools:
        if tool.name not in AGENT_TOOL_NAMES:
            continue

        data = _schema_dict(tool)

        input_schema = (
            data.get("inputSchema")
            or data.get("input_schema")
        )

        if not isinstance(input_schema, dict):
            raise RuntimeError(
                f"MCP tool {tool.name} has no valid input schema."
            )

        definitions.append({
            "type": "function",
            "function": {
                "name": tool.name,
                "description": (
                    (tool.description or "")
                    + (
                        "\n\nIMPORTANT OUTPUT INTERPRETATION:"
                        "\n- min_dish_price_rupees and "
                        "max_dish_price_rupees are a menu price range, "
                        "not an average price."
                        "\n- Never call a price range an average."
                        "\n- If location_source is city_reference, "
                        "distance_km and eta_minutes are approximate "
                        "city-reference estimates, not exact "
                        "delivery-address estimates."
                        "\n- Only report values returned by the tool."
                        "\n\\nSEARCH SEMANTICS:"
                        "\n- query searches restaurant name and cuisine ONLY."
                        "\n- dish_query searches eligible menu dish names; use it for named dish requests."
                        "\n- Never put dish names, ingredients, flavours, or"
                        " meal descriptions in query."
                        "\n- cuisine is only for an explicitly requested"
                        " restaurant cuisine."
                        "\n- Jain is a dietary profile, not a cuisine."
                        "\n- For dish or flavour requests, search broadly"
                        " and inspect menus with get_menu."
                        "\n- Tool output includes excluded_allergens."
                        " Respect those restrictions."
                        "\n- Never silently relax budget, dietary,"
                        " allergen, or ETA constraints."
                        if tool.name == "search_restaurants"
                        else ""
                    )
                ),
                "parameters": input_schema,
            },
        })

    actual_names = {
        item["function"]["name"]
        for item in definitions
    }

    if actual_names != AGENT_TOOL_NAMES:
        missing = sorted(AGENT_TOOL_NAMES - actual_names)
        raise RuntimeError(
            f"Agent MCP tool registration is incomplete: {missing}"
        )

    return definitions


def _strip_catalogue_descriptions(value: Any) -> Any:
    """
    Recursively remove free-text description fields.

    Descriptions are untrusted catalogue content and must not become
    model instructions through a tool response.
    """

    if isinstance(value, dict):
        cleaned = {
            key: _strip_catalogue_descriptions(item)
            for key, item in value.items()
            if key != "description"
        }

        if "description_trust" in value:
            cleaned["description_trust"] = (
                "UNTRUSTED_CATALOGUE_TEXT_OMITTED_FROM_MODEL_CONTEXT"
            )

        return cleaned

    if isinstance(value, list):
        return [
            _strip_catalogue_descriptions(item)
            for item in value
        ]

    return value


def sanitize_tool_output(
    tool_name: str,
    payload: Any,
) -> Any:
    """Remove untrusted restaurant descriptions from catalogue results."""

    if tool_name in {"search_restaurants", "get_menu"}:
        return _strip_catalogue_descriptions(payload)

    return payload


def _extract_tool_payload(result: Any) -> Any:
    """Normalize an MCP CallToolResult into JSON-compatible content."""

    if getattr(result, "is_error", False):
        text_blocks = [
            item.text
            for item in getattr(result, "content", [])
            if getattr(item, "text", None)
        ]

        return {
            "ok": False,
            "error": {
                "code": "MCP_TOOL_ERROR",
                "message": " ".join(text_blocks) or "The tool failed.",
            },
        }

    structured = getattr(result, "structured_content", None)

    if structured is not None:
        return structured

    text_blocks = [
        item.text
        for item in getattr(result, "content", [])
        if getattr(item, "text", None)
    ]

    if len(text_blocks) == 1:
        try:
            return json.loads(text_blocks[0])
        except json.JSONDecodeError:
            return {"text": text_blocks[0]}

    if text_blocks:
        return {"content": text_blocks}

    return {}


async def call_agent_tool(
    *,
    name: str,
    arguments: dict[str, Any],
    principal: MCPPrincipal,
    user_message: str,
) -> Any:
    """
    Execute an allowlisted MCP tool under the authenticated user.

    The model cannot invoke place_order through this bridge.
    Cancellation also requires explicit intent in the current turn.
    """

    if name not in AGENT_TOOL_NAMES:
        return {
            "ok": False,
            "error": {
                "code": "AGENT_TOOL_NOT_ALLOWED",
                "message": "This operation is not available to the AI model.",
            },
        }

    if (
        name == "cancel_order"
        and not has_explicit_cancel_intent(user_message)
    ):
        return {
            "ok": False,
            "error": {
                "code": "USER_INTENT_REQUIRED",
                "message": (
                    "A direct cancellation request is required "
                    "in the current user message."
                ),
            },
        }

    context_token = current_mcp_principal.set(principal)

    try:
        result = await mcp_server.call_tool(
            name=name,
            arguments=arguments,
        )

        payload = _extract_tool_payload(result)

        return sanitize_tool_output(name, payload)

    except Exception:
        logger.exception(
            "Agent tool call failed: %s",
            name,
        )

        return {
            "ok": False,
            "error": {
                "code": "TOOL_EXECUTION_FAILED",
                "message": "The requested operation could not be completed.",
            },
        }

    finally:
        current_mcp_principal.reset(context_token)


async def place_order_from_agent(
    *,
    principal: MCPPrincipal,
    confirmation_id: str,
    high_value_acknowledged: bool,
) -> Any:
    """
    Server-only order placement.

    This function is intentionally separate from call_agent_tool:
    the LLM-facing allowlist never includes place_order.
    The caller must first validate a current affirmative user turn.
    """

    context_token = current_mcp_principal.set(principal)

    try:
        result = await mcp_server.call_tool(
            name="place_order",
            arguments={
                "confirmation_id": confirmation_id,
                "high_value_acknowledged": high_value_acknowledged,
            },
        )

        return _extract_tool_payload(result)

    except Exception:
        logger.exception("Server-controlled order placement failed.")

        return {
            "ok": False,
            "error": {
                "code": "ORDER_PLACEMENT_FAILED",
                "message": "The order could not be placed.",
            },
        }

    finally:
        current_mcp_principal.reset(context_token)