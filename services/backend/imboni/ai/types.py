"""One shape for every provider, so nothing outside imboni.ai depends on a provider's format.

A conversation is plain JSON: it is saved between steps and may outlive this process.
"""

from dataclasses import dataclass, field
from typing import Any, Literal, NotRequired, Protocol, TypedDict

Effort = Literal["low", "medium", "high"]
Tier = Literal["economy", "standard", "advanced"]
TIERS: tuple[Tier, ...] = ("economy", "standard", "advanced")


class Call(TypedDict):
    """An action that a model asks for. Asking is all it can do."""

    id: str
    name: str
    arguments: dict[str, Any]


class Result(TypedDict):
    call_id: str
    name: str
    content: str
    is_error: bool


class Turn(TypedDict):
    role: Literal["user", "assistant", "tool"]
    text: NotRequired[str]
    calls: NotRequired[list[Call]]
    results: NotRequired[list[Result]]
    # The provider's own form of an assistant turn. Sent back unchanged to that provider only.
    provider: NotRequired[str]
    raw: NotRequired[list[dict[str, Any]]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass(frozen=True)
class Request:
    system: str
    turns: list[Turn]
    # Filled in once a model is chosen.
    model: str = ""
    effort: Effort = "medium"
    max_tokens: int = 16_000
    tools: list[ToolSpec] = field(default_factory=list)
    # Ask for an answer that fits this JSON schema. Callers still validate it.
    answer_schema: dict[str, Any] | None = None
    timeout: float = 180


@dataclass(frozen=True)
class Usage:
    input_tokens: int  # not from a cache
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class Reply:
    text: str
    calls: list[Call]
    usage: Usage
    model: str  # the one that answered, which can differ from the one asked
    raw: list[dict[str, Any]]


Problem = Literal[
    "credentials",
    "busy",
    "unavailable",
    "timeout",
    "invalid_request",
    "declined",
    "too_long",
    "unusable_answer",
]
TEMPORARY: tuple[Problem, ...] = ("busy", "unavailable", "timeout")


class ProviderError(Exception):
    """What went wrong, without the provider's own words: those can describe our account."""

    def __init__(self, problem: Problem, usage: Usage | None = None) -> None:
        super().__init__(problem)
        self.problem = problem
        self.usage = usage

    @property
    def temporary(self) -> bool:
        return self.problem in TEMPORARY

    @property
    def cost_unknown(self) -> bool:
        """The provider may have done the work, and may charge for it."""
        return self.problem == "timeout"


class Adapter(Protocol):
    """Add a provider by writing one of these, then listing it in providers.ADAPTERS."""

    default_url: str

    async def respond(self, key: str, url: str, request: Request) -> Reply: ...

    async def check(self, key: str, url: str) -> None:
        """Prove that the key works without paying for an answer."""


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Every field required and no others allowed. Providers need this to hold a model to it."""

    def fix(node: Any) -> Any:
        if isinstance(node, list):
            return [fix(item) for item in node]
        if not isinstance(node, dict):
            return node
        # Limits such as maxLength aren't supported everywhere. Our own validation applies them.
        dropped = {"title", "default", "maxLength", "minLength", "pattern", "format"}
        dropped |= {"maxItems", "minItems", "maximum", "minimum"}
        if "properties" in node:
            properties = {name: fix(value) for name, value in node["properties"].items()}
            rest = {k: fix(v) for k, v in node.items() if k not in dropped | {"properties"}}
            return {
                **rest,
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False,
            }
        return {k: fix(v) for k, v in node.items() if k not in dropped}

    fixed: dict[str, Any] = fix(schema)
    if fixed.get("type") == "object" and "properties" not in fixed:
        fixed |= {"properties": {}, "required": [], "additionalProperties": False}
    return fixed
