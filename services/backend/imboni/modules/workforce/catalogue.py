"""What an AI employee can be given: tools, models, ways of working. Shared by every company."""

from typing import Literal, get_args

from pydantic import BaseModel

from imboni.ai.providers import MODELS, ProviderCode

# The product owner's labels. "unavailable" means nothing in this product can do it yet.
Availability = Literal["implemented", "simulated", "awaiting_credentials", "unavailable"]
Autonomy = Literal["advisory", "assisted", "approved_autonomous", "controlled_autonomous"]
AUTONOMY_ORDER: tuple[Autonomy, ...] = get_args(Autonomy)

ToolCode = Literal[
    "documents.search",
    "tasks.read",
    "tasks.create",
    "messages.post",
    "approvals.request",
    "reports.draft",
    "email.draft",
    "email.send",
    "calendar.manage",
    "web.research",
    "crm.update",
    "accounting.read",
    "workflows.run",
    "systems.monitor",
]
ApprovalCategory = Literal[
    "financial",
    "legal",
    "personnel",
    "cybersecurity",
    "production",
    "external_communication",
    "data_deletion",
]
# From section 6 of the master instructions. No company, role or AI employee can remove these.
ALWAYS_APPROVED: tuple[ApprovalCategory, ...] = (
    "financial",
    "legal",
    "personnel",
    "cybersecurity",
    "production",
)
KpiPeriod = Literal["daily", "weekly", "monthly", "quarterly", "yearly"]
Tone = Literal["professional", "friendly", "formal", "empathetic", "direct"]
Detail = Literal["brief", "balanced", "thorough"]
Effort = Literal["low", "medium", "high"]


class Tool(BaseModel):
    code: ToolCode
    name: str
    description: str
    leaves_company: bool
    status: Availability = "unavailable"


class Choice(BaseModel):
    code: str
    name: str
    description: str = ""
    always_on: bool = False


class Model(BaseModel):
    code: str
    name: str
    supports_temperature: bool
    supports_effort: bool


class Provider(BaseModel):
    code: ProviderCode
    name: str
    status: Availability
    models: list[Model]


class Catalogue(BaseModel):
    tools: list[Tool]
    providers: list[Provider]
    autonomy: list[Choice]
    approval_categories: list[Choice]
    writing_help: Availability
    portrait_generation: Availability
    ai_requests_per_day: int


_TOOLS: tuple[tuple[ToolCode, str, str, bool], ...] = (
    ("documents.search", "Search documents", "Find facts in its knowledge sources", False),
    ("tasks.read", "Read tasks", "See the tasks it may work on", False),
    ("tasks.create", "Create tasks", "Hand work to people or other AI employees", False),
    ("messages.post", "Post messages", "Write in the company's channels", False),
    ("approvals.request", "Ask for approval", "Send a request to a person", False),
    ("reports.draft", "Draft reports", "Prepare a report for someone to check", False),
    ("email.draft", "Draft emails", "Write an email without sending it", False),
    ("email.send", "Send emails", "Send an email outside the company", True),
    ("calendar.manage", "Manage calendars", "Propose, book and move meetings", True),
    ("web.research", "Research the web", "Look things up on public websites", True),
    ("crm.update", "Update the CRM", "Read and change customer records", True),
    ("accounting.read", "Read the accounts", "See invoices, bills and balances", True),
    ("workflows.run", "Run workflows", "Start an approved automation", True),
    ("systems.monitor", "Monitor systems", "Watch systems the company has authorised", True),
)
TOOLS = [
    Tool(code=code, name=name, description=description, leaves_company=outside)
    for code, name, description, outside in _TOOLS
]
AUTONOMY = [
    Choice(code="advisory", name="Advisory", description="Suggests. People do everything."),
    Choice(code="assisted", name="Assisted", description="Prepares work. A person carries it out."),
    Choice(
        code="approved_autonomous",
        name="Approved autonomous",
        description="Carries out work after a person approves each action.",
    ),
    Choice(
        code="controlled_autonomous",
        name="Controlled autonomous",
        description="Carries out routine work within its limits. Sensitive actions need approval.",
    ),
]
APPROVALS = [
    Choice(code=code, name=name, always_on=code in ALWAYS_APPROVED)
    for code, name in (
        ("financial", "Money and payments"),
        ("legal", "Contracts and legal commitments"),
        ("personnel", "Decisions about people's jobs"),
        ("cybersecurity", "Security changes"),
        ("production", "Changes to live systems"),
        ("external_communication", "Messages to anyone outside the company"),
        ("data_deletion", "Deleting data"),
    )
]


def catalogue(*, anthropic_ready: bool, ai_requests_per_day: int) -> Catalogue:
    anthropic: Availability = "implemented" if anthropic_ready else "awaiting_credentials"
    return Catalogue(
        tools=TOOLS,
        providers=[
            Provider(
                code="anthropic",
                name="Anthropic",
                status=anthropic,
                models=[
                    Model(code=c, name=n, supports_temperature=False, supports_effort=True)
                    for c, n in MODELS["anthropic"].items()
                ],
            ),
            Provider(code="openai", name="OpenAI", status="unavailable", models=[]),
            Provider(code="google", name="Google Gemini", status="unavailable", models=[]),
        ],
        autonomy=AUTONOMY,
        approval_categories=APPROVALS,
        writing_help=anthropic,
        portrait_generation="unavailable",
        ai_requests_per_day=ai_requests_per_day,
    )
