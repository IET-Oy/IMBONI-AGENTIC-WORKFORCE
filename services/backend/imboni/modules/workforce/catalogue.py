"""What an AI employee can be given: tools, models, ways of working. Shared by every company."""

from typing import Literal, NamedTuple, get_args

from pydantic import BaseModel

from imboni.ai.models import ProviderCode
from imboni.ai.pictures import DRAWERS
from imboni.ai.types import Tier
from imboni.modules.intelligence.connections import AIProvider

# The product owner's labels. "unavailable" means nothing in this product can do it yet.
Availability = Literal["implemented", "simulated", "awaiting_credentials", "unavailable"]
Autonomy = Literal["advisory", "assisted", "approved_autonomous", "controlled_autonomous"]
AUTONOMY_ORDER: tuple[Autonomy, ...] = get_args(Autonomy)

ToolCode = Literal[
    "documents.search",
    "documents.request",
    "records.read",
    "records.save",
    "integrations.read",
    "tasks.read",
    "tasks.create",
    "messages.post",
    "approvals.request",
    "actions.propose",
    "reports.draft",
    "email.draft",
    "work.delegate",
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
    "accounts",
    "external_communication",
    "data_deletion",
]
# Section 6 of the master instructions, and account changes from prompt 7. No company, role or
# AI employee can remove these.
ALWAYS_APPROVED: tuple[ApprovalCategory, ...] = (
    "financial",
    "legal",
    "personnel",
    "cybersecurity",
    "production",
    "accounts",
)
Risk = Literal["low", "medium", "high", "critical"]
RISKS: tuple[Risk, ...] = get_args(Risk)
ActionType = Literal[
    "payment",
    "financial_commitment",
    "legal_agreement",
    "hr_decision",
    "security_remediation",
    "account_change",
    "production_operation",
    "internal_work",
    "internal_message",
    "external_message",
    "data_deletion",
    "other",
]


class ActionKind(NamedTuple):
    name: str
    category: ApprovalCategory | None
    # The least risk a request of this kind has. A model can say more, never less.
    risk: Risk


ACTION_TYPES: dict[ActionType, ActionKind] = {
    "payment": ActionKind("Payment", "financial", "high"),
    "financial_commitment": ActionKind("Financial commitment", "financial", "high"),
    "legal_agreement": ActionKind("Legal agreement", "legal", "high"),
    "hr_decision": ActionKind("HR decision", "personnel", "high"),
    "security_remediation": ActionKind("Security remediation", "cybersecurity", "high"),
    "account_change": ActionKind("Account change", "accounts", "medium"),
    "production_operation": ActionKind("Production operation", "production", "high"),
    "internal_work": ActionKind("Work inside Imboni", None, "low"),
    "internal_message": ActionKind("Message inside the company", None, "low"),
    "external_message": ActionKind("Sent outside the company", "external_communication", "medium"),
    "data_deletion": ActionKind("Deleting data", "data_deletion", "high"),
    "other": ActionKind("Other", None, "low"),
}


class Act(NamedTuple):
    # Raise it when the meaning changes. Approvals given to an older version stop counting.
    version: int
    action_type: ActionType


# The tools that change something others see. Their code is in the execution module.
ACTS: dict[ToolCode, Act] = {
    "tasks.create": Act(1, "internal_work"),
    "workflows.run": Act(1, "internal_work"),
    "messages.post": Act(1, "internal_message"),
    "records.save": Act(1, "internal_work"),
}


def sensitive(action_type: ActionType) -> bool:
    """A person has to approve each one, whatever the rules say."""
    return ACTION_TYPES[action_type].category in ALWAYS_APPROVED


KpiPeriod = Literal["daily", "weekly", "monthly", "quarterly", "yearly"]
MeasureCode = Literal[
    "tasks_completed",
    "on_time_rate",
    "first_time_rate",
    "rework_rate",
    "response_hours",
    "approval_hours",
    "failure_rate",
    "ai_cost",
    "cost_per_task",
]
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
    tier: Tier


class Provider(BaseModel):
    code: ProviderCode
    name: str
    status: Availability
    # Whether the company allows it.
    enabled: bool
    models: list[Model]


class Catalogue(BaseModel):
    tools: list[Tool]
    providers: list[Provider]
    autonomy: list[Choice]
    approval_categories: list[Choice]
    writing_help: Availability
    portrait_generation: Availability
    ai_requests_per_day: int


# The rest are named so a company can plan for them. Nothing in this product can run them yet.
IMPLEMENTED: frozenset[ToolCode] = frozenset(
    {
        "documents.search",
        "documents.request",
        "records.read",
        "records.save",
        "systems.monitor",
        "integrations.read",
        "tasks.read",
        "tasks.create",
        "messages.post",
        "approvals.request",
        "actions.propose",
        "reports.draft",
        "email.draft",
        "work.delegate",
        "workflows.run",
    }
)
_TOOLS: tuple[tuple[ToolCode, str, str, bool], ...] = (
    ("documents.search", "Search documents", "Find facts in its knowledge sources", False),
    (
        "documents.request",
        "Ask for documents",
        "Ask a person for a missing file, wait for it and go on with it",
        False,
    ),
    ("records.read", "Read records", "See its department's records and shared ones", False),
    ("records.save", "Save records", "Add and change its department's records", False),
    (
        "integrations.read",
        "Read outside services",
        "Look things up in the services it was given under Integrations",
        False,
    ),
    ("tasks.read", "Read tasks", "See its own tasks and its department's", False),
    ("tasks.create", "Create tasks", "Add a task for people or other AI employees", False),
    ("messages.post", "Post messages", "Write in the company's channels", False),
    (
        "approvals.request",
        "Ask for approval",
        "Ask a person to decide, and wait for the answer",
        False,
    ),
    (
        "actions.propose",
        "Propose a sensitive action",
        "Propose a payment, contract, HR decision or similar. A person decides and does it",
        False,
    ),
    ("reports.draft", "Draft reports", "Prepare a report for someone to check", False),
    ("email.draft", "Draft emails", "Write an email without sending it", False),
    (
        "work.delegate",
        "Delegate work",
        "Give part of its work to a colleague and use the result",
        False,
    ),
    ("email.send", "Send emails", "Send an email outside the company", True),
    ("calendar.manage", "Manage calendars", "Propose, book and move meetings", True),
    ("web.research", "Research the web", "Look things up on public websites", True),
    ("crm.update", "Update the CRM", "Read and change customer records", True),
    ("accounting.read", "Read the accounts", "See invoices, bills and balances", True),
    ("workflows.run", "Run workflows", "Start one of the company's active workflows", False),
    (
        "systems.monitor",
        "Check authorised systems",
        "List the systems your company authorised, and look at its websites from outside",
        True,
    ),
)
TOOLS = [
    Tool(
        code=code,
        name=name,
        description=description,
        leaves_company=outside,
        status="implemented" if code in IMPLEMENTED else "unavailable",
    )
    for code, name, description, outside in _TOOLS
]
AUTONOMY = [
    Choice(code="advisory", name="Advisory", description="Only proposes. People do everything."),
    Choice(
        code="assisted",
        name="Assisted",
        description="Prepares each action. A person confirms it before it happens.",
    ),
    Choice(
        code="approved_autonomous",
        name="Approved autonomous",
        description="Carries out routine actions that have a standing approval. Asks for the rest.",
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
        ("accounts", "Changes to accounts and access"),
        ("external_communication", "Messages to anyone outside the company"),
        ("data_deletion", "Deleting data"),
    )
]


def catalogue(providers: list[AIProvider], *, ai_requests_per_day: int) -> Catalogue:
    usable = [p for p in providers if p.enabled and p.status != "awaiting_credentials"]
    return Catalogue(
        tools=TOOLS,
        providers=[
            Provider(
                code=p.code,
                name=p.name,
                status=p.status,
                enabled=p.enabled,
                models=[Model(code=m.code, name=m.name, tier=m.tier) for m in p.models],
            )
            for p in providers
        ],
        autonomy=AUTONOMY,
        approval_categories=APPROVALS,
        writing_help=usable[0].status if usable else "awaiting_credentials",
        portrait_generation=next(
            (p.status for p in usable if p.code in DRAWERS), "awaiting_credentials"
        ),
        ai_requests_per_day=ai_requests_per_day,
    )
