import json
from typing import Any

import openai

from imboni.ai.types import (
    Call,
    Problem,
    ProviderError,
    Reply,
    Request,
    Turn,
    Usage,
    strict_schema,
)


class OpenAIAdapter:
    """The Responses API, with nothing stored at OpenAI."""

    default_url = "https://api.openai.com/v1"

    def client(self, key: str, url: str, timeout: float) -> openai.AsyncOpenAI:
        return openai.AsyncOpenAI(api_key=key, base_url=url, timeout=timeout, max_retries=0)

    async def check(self, key: str, url: str) -> None:
        async with self.client(key, url, 20) as client:
            try:
                await client.models.list()
            except openai.APIError as exc:
                raise ProviderError(problem_of(exc)) from exc

    async def respond(self, key: str, url: str, request: Request) -> Reply:
        async with self.client(key, url, request.timeout) as client:
            try:
                try:
                    response = await self._send(client, request, _items(request.turns, True))
                except openai.BadRequestError:
                    if not any("raw" in turn for turn in request.turns):
                        raise
                    response = await self._send(client, request, _items(request.turns, False))
            except openai.APIError as exc:
                raise ProviderError(problem_of(exc)) from exc
        used = response.usage
        usage = Usage(0, 0)
        if used:
            cached = used.input_tokens_details.cached_tokens or 0
            # Missing from servers that don't report it.
            written = getattr(used.input_tokens_details, "cache_write_tokens", 0) or 0
            usage = Usage(
                max(used.input_tokens - cached - written, 0), used.output_tokens, cached, written
            )
        if response.status != "completed":
            reason = response.incomplete_details and response.incomplete_details.reason
            stops: dict[str | None, Problem] = {
                "max_output_tokens": "too_long",
                "content_filter": "declined",
            }
            raise ProviderError(stops.get(reason, "unusable_answer"), usage)
        text, calls = "", list[Call]()
        for item in response.output:
            if item.type == "message":
                for part in item.content:
                    if part.type == "refusal":
                        raise ProviderError("declined", usage)
                    text += part.text
            elif item.type == "function_call":
                calls.append(
                    {"id": item.call_id, "name": item.name, "arguments": _object(item.arguments)}
                )
        return Reply(
            text=text.strip(),
            calls=calls,
            usage=usage,
            model=response.model,
            raw=[item.to_dict(mode="json") for item in response.output],
        )

    async def _send(self, client: openai.AsyncOpenAI, request: Request, items: list[Any]) -> Any:
        tools: list[Any] = [
            {
                "type": "function",
                "name": t.name,
                "description": t.description,
                "parameters": strict_schema(t.schema),
                "strict": True,
            }
            for t in request.tools
        ]
        shape: Any = openai.omit
        if request.answer_schema:
            schema = strict_schema(request.answer_schema)
            shape = {
                "format": {"type": "json_schema", "name": "answer", "schema": schema}
                | {"strict": True}
            }
        return await client.responses.create(
            model=request.model,
            instructions=request.system,
            input=items,
            tools=tools or openai.omit,
            text=shape,
            reasoning={"effort": request.effort},
            max_output_tokens=request.max_tokens,
            store=False,
            # Nothing is stored there, so its reasoning travels with the conversation, encrypted.
            include=["reasoning.encrypted_content"],
        )


def _object(arguments: str) -> dict[str, Any]:
    try:
        value = json.loads(arguments)
    except ValueError:
        value = None
    # Kept as it came, so the check on the tool's input refuses it and the model can try again.
    return value if isinstance(value, dict) else {"invalid_json": arguments[:2000]}


def _items(turns: list[Turn], with_raw: bool) -> list[Any]:
    items: list[Any] = []
    for turn in turns:
        if turn["role"] == "user":
            items.append({"role": "user", "content": turn["text"]})
        elif turn["role"] == "tool":
            items += [
                {
                    "type": "function_call_output",
                    "call_id": r["call_id"],
                    "output": f"Error: {r['content']}" if r["is_error"] else r["content"],
                }
                for r in turn["results"]
            ]
        elif with_raw and turn.get("provider") == "openai":
            items += turn["raw"]
        else:
            if turn.get("text"):
                items.append({"role": "assistant", "content": turn["text"]})
            items += [
                {
                    "type": "function_call",
                    "call_id": c["id"],
                    "name": c["name"],
                    "arguments": json.dumps(c["arguments"]),
                }
                for c in turn.get("calls", [])
            ]
    return items


def problem_of(exc: openai.APIError) -> Problem:
    if isinstance(exc, openai.APITimeoutError):
        return "timeout"
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return "credentials"
    if isinstance(exc, openai.RateLimitError):
        return "busy"
    if isinstance(exc, openai.APIStatusError) and exc.status_code < 500:
        return "invalid_request"
    return "unavailable"
