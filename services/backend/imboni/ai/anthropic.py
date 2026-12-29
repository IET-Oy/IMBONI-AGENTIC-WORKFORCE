from typing import Any

import anthropic

from imboni.ai.types import Problem, ProviderError, Reply, Request, Turn, Usage, strict_schema

# These can hand a request they decline to another Claude model.
_WITH_FALLBACK = {"claude-opus-5-6", "claude-sonnet-5-6"}
_FALLBACK_BETA = ["server-side-fallback-2026-07-01"]


class AnthropicAdapter:
    default_url = "https://api.anthropic.com"

    def _client(self, key: str, url: str, timeout: float) -> anthropic.AsyncAnthropic:
        # Both are always given, so the SDK never picks up credentials from the environment.
        # No hidden retries: every request to a provider is recorded.
        return anthropic.AsyncAnthropic(api_key=key, base_url=url, timeout=timeout, max_retries=0)

    async def check(self, key: str, url: str) -> None:
        async with self._client(key, url, 20) as client:
            try:
                await client.models.list(limit=1)
            except anthropic.APIError as exc:
                raise ProviderError(_problem(exc)) from exc

    async def respond(self, key: str, url: str, request: Request) -> Reply:
        async with self._client(key, url, request.timeout) as client:
            try:
                try:
                    response = await self._send(client, request, _messages(request.turns, True))
                except anthropic.BadRequestError:
                    if not any("raw" in turn for turn in request.turns):
                        raise
                    # Reasoning is tied to the account and model that wrote it. After a change of
                    # either, the conversation still works without it.
                    response = await self._send(client, request, _messages(request.turns, False))
            except anthropic.APIError as exc:
                raise ProviderError(_problem(exc)) from exc
            except ValueError as exc:
                raise ProviderError("unusable_answer") from exc
        used = response.usage
        usage = Usage(
            used.input_tokens,
            used.output_tokens,
            used.cache_read_input_tokens or 0,
            used.cache_creation_input_tokens or 0,
        )
        stops: dict[str | None, Problem] = {"refusal": "declined", "max_tokens": "too_long"}
        if response.stop_reason not in ("end_turn", "tool_use"):
            raise ProviderError(stops.get(response.stop_reason, "unusable_answer"), usage)
        return Reply(
            text="".join(b.text for b in response.content if b.type == "text").strip(),
            calls=[
                {"id": b.id, "name": b.name, "arguments": dict(b.input)}
                for b in response.content
                if b.type == "tool_use"
            ],
            usage=usage,
            model=response.model,
            raw=[b.to_dict(mode="json") for b in response.content],
        )

    async def _send(
        self, client: anthropic.AsyncAnthropic, request: Request, messages: list[Any]
    ) -> Any:
        output: dict[str, Any] = {"effort": request.effort}
        if request.answer_schema:
            schema = strict_schema(request.answer_schema)
            output["format"] = {"type": "json_schema", "schema": schema}
        tools: list[Any] = [
            {"name": t.name, "description": t.description, "input_schema": strict_schema(t.schema)}
            for t in request.tools
        ]
        options: dict[str, Any] = {"output_config": output}
        if tools:
            options |= {"tools": tools, "cache_control": {"type": "ephemeral"}}
        if request.model in _WITH_FALLBACK:
            options |= {"betas": _FALLBACK_BETA, "fallbacks": "default"}
        return await client.beta.messages.create(
            model=request.model,
            max_tokens=request.max_tokens,
            system=request.system,
            messages=messages,
            **options,
        )


def _messages(turns: list[Turn], with_raw: bool) -> list[Any]:
    messages: list[Any] = []
    for turn in turns:
        if turn["role"] == "tool":
            content: Any = [
                {
                    "type": "tool_result",
                    "tool_use_id": r["call_id"],
                    "content": r["content"],
                    "is_error": r["is_error"],
                }
                for r in turn["results"]
            ]
            messages.append({"role": "user", "content": content})
        elif turn["role"] == "user":
            messages.append({"role": "user", "content": turn["text"]})
        elif with_raw and turn.get("provider") == "anthropic":
            messages.append({"role": "assistant", "content": turn["raw"]})
        else:
            blocks: list[Any] = [{"type": "text", "text": turn["text"]}] if turn.get("text") else []
            blocks += [
                {"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["arguments"]}
                for c in turn.get("calls", [])
            ]
            messages.append({"role": "assistant", "content": blocks or "(no answer)"})
    return messages


def _problem(exc: anthropic.APIError) -> Problem:
    if isinstance(exc, anthropic.APITimeoutError):
        return "timeout"
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return "credentials"
    if isinstance(exc, anthropic.RateLimitError):
        return "busy"
    if isinstance(exc, anthropic.APIStatusError) and exc.status_code < 500:
        return "invalid_request"
    return "unavailable"
