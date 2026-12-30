from typing import Any
from uuid import uuid4

import httpx
from google import genai
from google.genai import errors, types

from imboni.ai.types import (
    Call,
    Effort,
    Problem,
    ProviderError,
    Reply,
    Request,
    Turn,
    Usage,
    strict_schema,
)

_THINKING: dict[Effort, types.ThinkingLevel] = {
    "low": types.ThinkingLevel.LOW,
    "medium": types.ThinkingLevel.MEDIUM,
    "high": types.ThinkingLevel.HIGH,
}
_DECLINED = {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}


class GoogleAdapter:
    default_url = "https://generativelanguage.googleapis.com"

    def client(self, key: str, url: str, timeout: float) -> genai.Client:
        return genai.Client(
            api_key=key,
            vertexai=False,
            http_options=types.HttpOptions(
                base_url=url,
                timeout=int(timeout * 1000),
                retry_options=types.HttpRetryOptions(attempts=1),
                httpx_async_client=httpx.AsyncClient(timeout=timeout),
            ),
        )

    async def check(self, key: str, url: str) -> None:
        async with self.client(key, url, 20).aio as client:
            try:
                await client.models.list(config={"page_size": 1})
            except (errors.APIError, httpx.HTTPError) as exc:
                raise ProviderError(problem_of(exc)) from exc

    async def respond(self, key: str, url: str, request: Request) -> Reply:
        config = types.GenerateContentConfig(
            system_instruction=request.system,
            max_output_tokens=request.max_tokens,
            thinking_config=types.ThinkingConfig(thinking_level=_THINKING[request.effort]),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        if request.tools:
            config.tools = [
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name=t.name,
                            description=t.description,
                            parameters_json_schema=strict_schema(t.schema),
                        )
                        for t in request.tools
                    ]
                )
            ]
        if request.answer_schema:
            config.response_mime_type = "application/json"
            config.response_json_schema = strict_schema(request.answer_schema)
        async with self.client(key, url, request.timeout).aio as client:
            try:
                response = await client.models.generate_content(
                    model=request.model,
                    contents=_contents(request.turns),
                    config=config,
                )
            except (errors.APIError, httpx.HTTPError) as exc:
                raise ProviderError(problem_of(exc)) from exc
        used = response.usage_metadata or types.GenerateContentResponseUsageMetadata()
        cached = used.cached_content_token_count or 0
        usage = Usage(
            max((used.prompt_token_count or 0) - cached, 0),
            # Reasoning is charged as output.
            (used.candidates_token_count or 0) + (used.thoughts_token_count or 0),
            cached,
        )
        candidate = response.candidates[0] if response.candidates else None
        if candidate is None:
            raise ProviderError("declined", usage)
        reason = candidate.finish_reason.value if candidate.finish_reason else "OTHER"
        if reason != "STOP":
            problem: Problem = "declined" if reason in _DECLINED else "unusable_answer"
            raise ProviderError("too_long" if reason == "MAX_TOKENS" else problem, usage)
        parts = (candidate.content and candidate.content.parts) or []
        calls: list[Call] = []
        for part in parts:
            if part.function_call:
                # An id is optional there and needed here. The answer goes back with the same one.
                part.function_call.id = part.function_call.id or f"call_{uuid4().hex}"
                calls.append(
                    {
                        "id": part.function_call.id,
                        "name": part.function_call.name or "",
                        "arguments": part.function_call.args or {},
                    }
                )
        return Reply(
            text="".join(p.text for p in parts if p.text and not p.thought).strip(),
            calls=calls,
            usage=usage,
            model=response.model_version or request.model,
            # Includes the signatures that Google needs back with a function's result.
            raw=[p.model_dump(mode="json", exclude_none=True) for p in parts],
        )


def _contents(turns: list[Turn]) -> list[types.Content]:
    contents = []
    for turn in turns:
        if turn["role"] == "user":
            contents.append(types.Content(role="user", parts=[types.Part(text=turn["text"])]))
        elif turn["role"] == "tool":
            parts = [
                types.Part(
                    function_response=types.FunctionResponse(
                        id=r["call_id"],
                        name=r["name"],
                        response={"error" if r["is_error"] else "output": r["content"]},
                    )
                )
                for r in turn["results"]
            ]
            contents.append(types.Content(role="user", parts=parts))
        elif turn.get("provider") == "google":
            parts = [types.Part.model_validate(part) for part in turn["raw"]]
            contents.append(types.Content(role="model", parts=parts))
        else:
            # Another provider's turn has no signature, so its calls are told as text.
            said = [turn["text"]] if turn.get("text") else []
            said += [f"(I used {c['name']} with {c['arguments']})" for c in turn.get("calls", [])]
            text = "\n".join(said) or "(no answer)"
            contents.append(types.Content(role="model", parts=[types.Part(text=text)]))
    return _pair_results(contents)


def _pair_results(contents: list[types.Content]) -> list[types.Content]:
    """A function's result may only follow a function call, so others become text as well."""
    known: set[str] = set()
    for content in contents:
        for part in content.parts or []:
            if part.function_call and part.function_call.id:
                known.add(part.function_call.id)
            answer = part.function_response
            if answer and answer.id not in known:
                values: Any = answer.response or {}
                part.function_response = None
                part.text = f"Result of {answer.name}: {next(iter(values.values()), '')}"
    return contents


def problem_of(exc: Exception) -> Problem:
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, errors.APIError):
        if exc.code in (401, 403):
            return "credentials"
        if exc.code == 429:
            return "busy"
        if exc.code == 400:
            # Google answers 400, not 401, to a key it doesn't know.
            return "credentials" if "API key" in (exc.message or "") else "invalid_request"
        if exc.code < 500:
            return "invalid_request"
    return "unavailable"
