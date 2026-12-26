from __future__ import annotations

import shutil
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "backend" / "src" / "twiggy_genie" / "agent" / "runtime.py"
AGENT_API = ROOT / "backend" / "src" / "twiggy_genie" / "api" / "agent.py"


def replace_once(source: str, old: str, new: str, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"Expected exactly one {label} anchor, found {count}. No files were changed.")
    return source.replace(old, new, 1)


def patch_runtime(source: str) -> str:
    if "def set_agent_event_sink(" in source:
        raise RuntimeError("Runtime already contains the SSE event-sink patch; refusing to apply it twice.")

    source = replace_once(
        source,
        "from __future__ import annotations\n",
        "from __future__ import annotations\n\nfrom contextvars import ContextVar\n",
        "runtime ContextVar import",
    )

    event_helpers = '''\n\n_AGENT_EVENT_SINK: ContextVar[Any] = ContextVar("twiggy_agent_event_sink", default=None)\n\n\ndef set_agent_event_sink(sink: Any) -> Any:\n    """Attach a per-request event sink; the context is copied into the agent task."""\n    return _AGENT_EVENT_SINK.set(sink)\n\n\ndef reset_agent_event_sink(token: Any) -> None:\n    _AGENT_EVENT_SINK.reset(token)\n\n\ndef _emit_agent_event(payload: dict[str, Any]) -> None:\n    sink = _AGENT_EVENT_SINK.get()\n    if sink is not None:\n        sink(payload)\n'''
    source = replace_once(
        source,
        "@dataclass(frozen=True)\nclass AgentTurnResult:",
        event_helpers + "\n\n@dataclass(frozen=True)\nclass AgentTurnResult:",
        "runtime AgentTurnResult declaration",
    )

    source = replace_once(
        source,
        "            if not isinstance(tool_name, str) or arguments is None:\n",
        '''            if isinstance(tool_name, str):\n                _emit_agent_event({\n                    "event": "tool_started",\n                    "tool_name": tool_name,\n                    "tool_call_id": str(tool_call_id),\n                })\n\n            if not isinstance(tool_name, str) or arguments is None:\n''',
        "runtime invalid-tool branch",
    )

    source = replace_once(
        source,
        '''                    tool_output=output,\n                )\n\n                messages.append({\n                    "role": "tool",\n''',
        '''                    tool_output=output,\n                )\n\n                _emit_agent_event({\n                    "event": "tool_completed",\n                    "tool_name": safe_tool_name,\n                    "tool_call_id": str(tool_call_id),\n                    "success": False,\n                })\n\n                messages.append({\n                    "role": "tool",\n''',
        "runtime invalid-tool completion event",
    )

    source = replace_once(
        source,
        "            output = await call_agent_tool(\n",
        "            output = await call_agent_tool(\n",
        "runtime tool invocation anchor",
    )
    # The start event has already been emitted immediately above argument validation.
    source = replace_once(
        source,
        '''                tool_output=output,\n            )\n\n            # A successful checkout preview is displayed by the server.\n''',
        '''                tool_output=output,\n            )\n\n            _emit_agent_event({\n                "event": "tool_completed",\n                "tool_name": tool_name,\n                "tool_call_id": str(tool_call_id),\n                "success": not _tool_error(output),\n            })\n\n            # A successful checkout preview is displayed by the server.\n''',
        "runtime successful-tool completion event",
    )
    return source


def patch_agent_api(source: str) -> str:
    if '"/chat/stream"' in source:
        raise RuntimeError("Agent API already contains /chat/stream; refusing to apply it twice.")

    source = replace_once(
        source,
        "import logging\n",
        "import asyncio\nimport json\nimport logging\n",
        "agent API asyncio/json imports",
    )
    source = replace_once(
        source,
        "from fastapi import APIRouter, Depends, HTTPException, Response\n",
        "from fastapi import APIRouter, Depends, HTTPException, Response\nfrom fastapi.responses import StreamingResponse\n",
        "agent API StreamingResponse import",
    )
    source = replace_once(
        source,
        "from twiggy_genie.agent.runtime import run_agent_turn\n",
        "from twiggy_genie.agent.runtime import (\n    reset_agent_event_sink,\n    run_agent_turn,\n    set_agent_event_sink,\n)\n",
        "agent API runtime imports",
    )

    route = '''

def _sse_event(event_name: str, payload: dict[str, Any]) -> str:
    data = json.dumps(payload, ensure_ascii=False, default=str)
    return f"event: {event_name}\\ndata: {data}\\n\\n"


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
                    yield ": keep-alive\\n\\n"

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
'''
    source = replace_once(
        source,
        '\n@router.post(\n    "/chat",\n',
        route + '\n@router.post(\n    "/chat",\n',
        "agent API chat route insertion point",
    )
    return source


def main() -> None:
    for path in (RUNTIME, AGENT_API):
        if not path.is_file():
            raise FileNotFoundError(f"Expected backend file not found: {path}")

    original_runtime = RUNTIME.read_text(encoding="utf-8")
    original_agent = AGENT_API.read_text(encoding="utf-8")

    # Build both patched files in memory first. An anchor mismatch changes neither file.
    patched_runtime = patch_runtime(original_runtime)
    patched_agent = patch_agent_api(original_agent)

    runtime_backup = RUNTIME.with_suffix(RUNTIME.suffix + ".before_webapp_sse.bak")
    agent_backup = AGENT_API.with_suffix(AGENT_API.suffix + ".before_webapp_sse.bak")
    if runtime_backup.exists() or agent_backup.exists():
        raise FileExistsError("A webapp SSE backup already exists. Inspect the existing patch before retrying.")

    shutil.copy2(RUNTIME, runtime_backup)
    shutil.copy2(AGENT_API, agent_backup)
    RUNTIME.write_text(patched_runtime, encoding="utf-8", newline="\n")
    AGENT_API.write_text(patched_agent, encoding="utf-8", newline="\n")

    print("Applied the SSE tool-activity patch.")
    print(f"Backup: {runtime_backup}")
    print(f"Backup: {agent_backup}")
    print("New endpoint: POST /api/agent/chat/stream")
    print("Events: connected, tool_started, tool_completed, assistant_final, done, stream_error")
    print("The original POST /api/agent/chat endpoint is unchanged.")


if __name__ == "__main__":
    main()
