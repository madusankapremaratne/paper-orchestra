"""Claude (Anthropic) backend for PaperOrchestra.

Every agent in this project builds its request as a list of "contents" (plain
strings, ``google.genai.types.Part`` objects, or dicts) plus a
``generation_configs`` dict, and sends it through
``utils.gemini_utils.call_gemini_with_contents``. That function hands any
``claude-*`` model name to ``call_claude_with_contents`` below, so the agents
themselves don't need to know which provider runs them.

Mapping from the Gemini-style config:
  * ``system_instruction``  -> ``system``
  * ``tools=[GoogleSearch]`` -> Claude's server-side web search tool
  * ``temperature``/``top_p``/``top_k`` -> dropped (current Claude models reject them)
  * everything else          -> ignored

Credentials: ``ANTHROPIC_API_KEY`` in ``.env``, or ``ant auth login``.
Optional env vars:
  * ``PAPER_ORCHESTRA_EFFORT``     low | medium | high | xhigh | max   (default: high)
  * ``PAPER_ORCHESTRA_MAX_TOKENS`` per-response output cap            (default: 64000)
"""

import base64
import os
import threading
import time
from typing import Any, Callable, Optional

import anthropic
import dotenv

dot_file = os.path.join(os.path.dirname(__file__), "../.env")
dotenv.load_dotenv(dot_file)

DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"

WEB_SEARCH_TOOL_TYPE = "web_search_20260318"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Models that accept server-side `fallbacks: "default"` on a safety refusal.
_FALLBACK_MODELS = {
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-fable-5",
}
# Cap on server-side continuations of one paused web-search turn.
_MAX_PAUSE_CONTINUATIONS = 8

_client = None
_client_lock = threading.Lock()


def is_claude_model(model_name: Optional[str]) -> bool:
    return bool(model_name) and model_name.lower().startswith("claude")


def get_claude_client() -> anthropic.Anthropic:
    """Shared client; reads ANTHROPIC_API_KEY or an `ant auth login` profile."""
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                _client = anthropic.Anthropic(max_retries=4)
    return _client


def _effort() -> str:
    return os.getenv("PAPER_ORCHESTRA_EFFORT", "high")


def _max_tokens() -> int:
    return int(os.getenv("PAPER_ORCHESTRA_MAX_TOKENS", "64000"))


# --------------------------------------------------------------------------- #
# Converting Gemini-style contents into Claude content blocks
# --------------------------------------------------------------------------- #
def _bytes_block(data: bytes, mime_type: str) -> dict:
    b64 = base64.standard_b64encode(data).decode("utf-8")
    if mime_type == "application/pdf":
        return {
            "type": "document",
            "source": {"type": "base64", "media_type": mime_type, "data": b64},
        }
    if mime_type.startswith("image/"):
        if mime_type == "image/jpg":
            mime_type = "image/jpeg"
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": mime_type, "data": b64},
        }
    # Unknown binary: send as text if it decodes, otherwise skip it.
    try:
        return {"type": "text", "text": data.decode("utf-8")}
    except UnicodeDecodeError:
        print(f"Warning: dropping unsupported attachment of type {mime_type}")
        return None


def _part_to_blocks(part: Any) -> list:
    if part is None:
        return []
    if isinstance(part, str):
        return [{"type": "text", "text": part}] if part.strip() else []
    if isinstance(part, dict):
        if "type" in part:  # already a Claude block
            return [part]
        if part.get("text"):
            return [{"type": "text", "text": part["text"]}]
        return []
    if isinstance(part, (list, tuple)):
        blocks = []
        for p in part:
            blocks.extend(_part_to_blocks(p))
        return blocks

    # google.genai.types.Part / Content (duck-typed so google-genai stays optional)
    if getattr(part, "parts", None):
        return _part_to_blocks(list(part.parts))
    text = getattr(part, "text", None)
    if text:
        return [{"type": "text", "text": text}]
    inline = getattr(part, "inline_data", None)
    if inline is not None and getattr(inline, "data", None):
        block = _bytes_block(inline.data, inline.mime_type or "application/octet-stream")
        return [block] if block else []
    return []


def contents_to_claude_blocks(contents: Any) -> list:
    blocks = _part_to_blocks(contents)
    # Claude recommends documents/images before the text that refers to them,
    # but the agents already order parts deliberately, so keep their order.
    return blocks


def _wants_web_search(tools: Any) -> bool:
    for tool in tools or []:
        if tool == "web_search":
            return True
        if isinstance(tool, dict) and (
            tool.get("google_search") is not None or tool.get("name") == "web_search"
        ):
            return True
        if getattr(tool, "google_search", None) is not None:
            return True
    return False


# --------------------------------------------------------------------------- #
# Main entry point
# --------------------------------------------------------------------------- #
def _stream_once(client, request: dict):
    with client.beta.messages.stream(**request) as stream:
        return stream.get_final_message()


def _run_claude(model_name: str, contents: Any, generation_configs: dict):
    generation_configs = generation_configs or {}
    blocks = contents_to_claude_blocks(contents)
    if not blocks:
        raise ValueError("Empty prompt: no content to send to Claude.")

    messages = [{"role": "user", "content": blocks}]
    request = {
        "model": model_name,
        "max_tokens": _max_tokens(),
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": _effort()},
        "messages": messages,
    }

    system = generation_configs.get("system_instruction")
    if system:
        if not isinstance(system, str):
            system = "\n\n".join(
                b["text"] for b in _part_to_blocks(system) if b.get("type") == "text"
            )
        request["system"] = system

    if _wants_web_search(generation_configs.get("tools")):
        request["tools"] = [
            {"type": WEB_SEARCH_TOOL_TYPE, "name": "web_search", "max_uses": 10}
        ]

    betas = []
    if model_name in _FALLBACK_MODELS:
        betas.append(FALLBACK_BETA)
        request["fallbacks"] = "default"
    if betas:
        request["betas"] = betas

    client = get_claude_client()
    response = _stream_once(client, request)

    # Web-search turns can pause server-side; send them back to continue.
    continuations = 0
    while response.stop_reason == "pause_turn" and continuations < _MAX_PAUSE_CONTINUATIONS:
        messages.append({"role": "assistant", "content": response.content})
        response = _stream_once(client, request)
        continuations += 1

    if response.stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        category = getattr(details, "category", None) if details else None
        raise RuntimeError(f"Claude declined the request (category: {category}).")

    text = "".join(b.text for b in response.content if b.type == "text")
    if response.stop_reason == "max_tokens":
        print(
            f"Warning: Claude hit max_tokens ({request['max_tokens']}); output may be "
            "truncated. Raise PAPER_ORCHESTRA_MAX_TOKENS if this keeps happening."
        )
    return text


def call_claude_with_contents(
    contents: Any,
    model_name: str,
    max_retries: int = 5,
    base_interval_sec: int = 5,
    result_parsing_func: Optional[Callable] = None,
    generation_configs: Optional[dict] = None,
    check_parsed_response_not_none: bool = True,
):
    """Same contract as ``call_gemini_with_contents``.

    Returns ``{"raw_response": str, "parsed_response": Any}``. Network errors,
    rate limits and 5xx are retried by the SDK itself; this loop only retries
    when the answer can't be parsed (e.g. malformed JSON).
    """
    if result_parsing_func is None:
        from utils.gemini_utils import parse_gemini_json_results

        result_parsing_func = parse_gemini_json_results

    raw_response = None
    parsed_response = None
    for attempt in range(max_retries):
        try:
            raw_response = _run_claude(model_name, contents, generation_configs)
            if not raw_response:
                raise ValueError("Empty text response from Claude")
            parsed_response = result_parsing_func(raw_response)
            if check_parsed_response_not_none:
                assert parsed_response is not None, (
                    f"Parsed response is None, Here is the raw response:\n{raw_response}"
                )
            return {"raw_response": raw_response, "parsed_response": parsed_response}

        except (anthropic.BadRequestError, anthropic.AuthenticationError,
                anthropic.PermissionDeniedError, anthropic.NotFoundError) as e:
            # Not fixable by retrying (bad request, too long, bad credentials).
            print(f"Error: Claude API rejected the request: {e}")
            raise
        except Exception as e:
            print(
                f"Warning: Claude call failed on attempt {attempt + 1} of {max_retries}. Error: {e}"
            )
            if attempt + 1 == max_retries:
                print(f"Error: All {max_retries} retry attempts failed.")
                raise
            delay = base_interval_sec * (2 ** (attempt - 1)) if attempt > 0 else 0
            if delay:
                print(f"Retrying in {delay} seconds...")
                time.sleep(delay)

    return {"raw_response": raw_response, "parsed_response": parsed_response}
