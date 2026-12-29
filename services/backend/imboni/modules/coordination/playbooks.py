"""Known ways to run a piece of work across departments. The Chief adapts them to the case;
the plan it makes still goes to the person."""

from dataclasses import dataclass

from pydantic import BaseModel


@dataclass(frozen=True)
class Step:
    key: str
    # The template the AI employee started from. Its name may have changed since.
    template: str
    work: str
    after: tuple[str, ...] = ()


@dataclass(frozen=True)
class Playbook:
    code: str
    name: str
    description: str
    ask: str
    steps: tuple[Step, ...]


class PlaybookInfo(BaseModel):
    code: str
    name: str
    description: str
    # What the person is asked to write.
    ask: str
    steps: list[str]


PLAYBOOKS = {
    p.code: p
    for p in (
        Playbook(
            "customer_project",
            "A customer project was won",
            "Takes a signed customer agreement to a running project across eight departments.",
            "Who is the customer, what did you agree, and by when? Attach the signed agreement.",
            (
                Step(
                    "deal",
                    "atlas",
                    "Record the opportunity and the signed agreement: customer, scope, value,"
                    " dates and what was promised. A written record; no CRM is connected.",
                ),
                Step(
                    "contract",
                    "justus",
                    "Review what the contract requires: obligations, deadlines, penalties, risks.",
                    ("deal",),
                ),
                Step(
                    "project",
                    "pulse",
                    "Create the milestones and the project plan.",
                    ("deal", "contract"),
                ),
                Step(
                    "finance",
                    "finn",
                    "Prepare the financial plan: budget, cash flow, invoicing dates and margin.",
                    ("deal", "contract", "project"),
                ),
                Step(
                    "staffing",
                    "hera",
                    "Identify which skills and how many people the project needs, and the gaps.",
                    ("project",),
                ),
                Step(
                    "procurement",
                    "mercury",
                    "Identify what has to be bought, from whom, and by when.",
                    ("project",),
                ),
                Step(
                    "operations",
                    "orion",
                    "Coordinate how the work is carried out: sequence, owners and dependencies.",
                    ("project", "staffing", "procurement"),
                ),
                Step(
                    "performance",
                    "sage",
                    "Say how performance is followed and what this means for the business.",
                    ("finance", "operations"),
                ),
            ),
        ),
    )
}


def listing() -> list[PlaybookInfo]:
    return [
        PlaybookInfo(
            code=p.code,
            name=p.name,
            description=p.description,
            ask=p.ask,
            steps=[s.work for s in p.steps],
        )
        for p in PLAYBOOKS.values()
    ]
