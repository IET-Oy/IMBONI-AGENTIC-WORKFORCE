"""The shape of an AI employee's profile. One definition for saving, templates and history."""

from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, StringConstraints, model_validator

from imboni.ai.models import MODELS, ProviderCode
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.modules.workforce.catalogue import (
    ALWAYS_APPROVED,
    ApprovalCategory,
    Autonomy,
    Detail,
    Effort,
    KpiPeriod,
    Tone,
    ToolCode,
)


def _unique[T](values: list[T]) -> list[T]:
    return list(dict.fromkeys(values))


Lines = Annotated[list[Annotated[str, text(300, 1)]], Field(max_length=20), AfterValidator(_unique)]
Skills = Annotated[list[Annotated[str, text(80, 1)]], Field(max_length=30), AfterValidator(_unique)]
Ids = Annotated[list[UUID], Field(max_length=50), AfterValidator(_unique)]
Tools = Annotated[list[ToolCode], AfterValidator(_unique)]
Hashtag = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, pattern=r"^[A-Za-z][A-Za-z0-9_]{1,29}$"
    ),
]
DisplayName = Annotated[str, text(80, 1)]


class Kpi(BaseModel):
    name: Annotated[str, text(120, 2)]
    target: Annotated[str, text(120, 1)]
    period: KpiPeriod = "monthly"


Kpis = Annotated[list[Kpi], Field(max_length=15)]


class AgentProfile(BaseModel):
    # Identity
    display_name: DisplayName
    hashtag: Hashtag
    job_title: Annotated[str, text(120, 2)]
    department_id: UUID | None = None
    # About
    biography: Annotated[str, text(2000)] = ""
    job_description: Annotated[str, text(5000)] = ""
    responsibilities: Lines = []
    skills: Skills = []
    # Knowledge and instructions
    document_ids: Ids = []
    knowledge_notes: Annotated[str, text(8000)] = ""
    system_instructions: Annotated[str, text(10000)] = ""
    tone: Tone = "professional"
    detail: Detail = "balanced"
    language: Annotated[str, text(60)] = ""
    # Model. None: one that suits each piece of work is chosen when it starts.
    model_provider: ProviderCode | None = None
    model: Annotated[
        str, StringConstraints(strip_whitespace=True, pattern=r"^[\w.:/-]{0,100}$")
    ] = ""
    temperature: Annotated[float, Field(ge=0, le=2)] | None = None
    effort: Effort | None = None
    # Limits
    tools: Tools = []
    autonomy: Autonomy = "advisory"
    approval_categories: Annotated[list[ApprovalCategory], Field(max_length=20)] = []
    # Goals and organisation
    kpis: Kpis = []
    manager_agent_id: UUID | None = None
    manager_member_id: UUID | None = None
    collaborator_ids: Ids = []

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.manager_agent_id and self.manager_member_id:
            raise ValueError("Choose one manager: a person or an AI employee")
        if bool(self.model_provider) != bool(self.model):
            raise ValueError("Choose both a provider and a model")
        # Always present, whatever was sent.
        extra = [c for c in self.approval_categories if c not in ALWAYS_APPROVED]
        self.approval_categories = [*ALWAYS_APPROVED, *_unique(extra)]
        return self


# Kept in the config column. The rest have columns or tables of their own.
CONFIG = (
    "job_description",
    "responsibilities",
    "skills",
    "knowledge_notes",
    "system_instructions",
    "tone",
    "detail",
    "language",
    "model_provider",
    "model",
    "temperature",
    "effort",
    "tools",
    "approval_categories",
    "kpis",
)
# What "restore default" replaces. Identity, place in the company and model stay as they are.
FROM_TEMPLATE = (
    "job_title",
    "biography",
    "job_description",
    "responsibilities",
    "skills",
    "system_instructions",
    "tone",
    "detail",
    "tools",
    "autonomy",
    "approval_categories",
    "kpis",
)


def check_model(profile: AgentProfile) -> None:
    """Checked when saving, not when reading: a saved profile must outlive a retired model."""
    problem = None
    model = MODELS.get(profile.model)
    if (profile.model or profile.model_provider) and (
        model is None or model.provider != profile.model_provider
    ):
        problem = "Choose one of the listed models."
    elif profile.temperature is not None:
        problem = "These models don't support a temperature setting."
    elif profile.effort is not None and model is None:
        problem = "Effort goes with a chosen model. Otherwise it follows the work."
    if problem:
        raise AppError(422, "invalid_model", problem)


def config_of(profile: AgentProfile) -> dict[str, Any]:
    return profile.model_dump(mode="json", include=set(CONFIG))


def missing_for_activation(profile: AgentProfile) -> list[str]:
    """What a person still has to fill in before this AI employee can be given work."""
    checks = (
        (profile.job_description, "a job description"),
        (profile.responsibilities, "at least one responsibility"),
        (profile.system_instructions, "instructions"),
    )
    return [name for value, name in checks if not value]
