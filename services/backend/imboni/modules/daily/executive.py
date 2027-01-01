"""What the Chief of Staff writes in the weekly executive report, the checks on it, and the order
of its recommendations.

It may only use what the departments submitted and the figures Imboni counted. A department without
a report stays a gap, with what that gap means."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from imboni.core.fields import Title, text
from imboni.modules.daily.facts import Facts
from imboni.modules.daily.writing import (
    Concerns,
    Line,
    Lines,
    Links,
    Ref,
    Words,
    known_numbers,
    loose_numbers,
    numbers,
    wrong_with_line,
)

Rating = Literal["none", "low", "medium", "high"]
# In the order of `Effort`: Python takes both for one type, and the API contract would vary.
Priority = Literal["low", "medium", "high"]
_POINTS: dict[Rating, int] = {"none": 0, "low": 1, "medium": 2, "high": 3}


class DepartmentPart(BaseModel):
    report: Ref = Field(description="The reference of its report, such as T1")
    summary: Annotated[str, text(1500, 1)]
    points: Annotated[list[Line], Field(max_length=8)] = Field(
        description="What the CEO should know. Cite the evidence in the report, such as T1.C2"
    )


class NotCovered(BaseModel):
    department: Ref = Field(description="The reference of the missing report, such as N1")
    implication: Words = Field(description="What the CEO can't judge because of it. No guesses")


class Proposal(BaseModel):
    action: Words = Field(description="One thing that the CEO can decide")
    reason: Words = Field(description="The facts that speak for it")
    refs: Annotated[list[Ref], Field(min_length=1, max_length=20)] = Field(
        description="The evidence, such as T1.O2 or Z3"
    )
    assumptions: Annotated[list[Words], Field(max_length=5)] = Field(
        description="What you assume and nobody has shown. Empty if nothing"
    )
    department: Ref = Field(description="Who would do it: a department's reference, T1 or N1")
    urgency: Rating
    financial: Rating = Field(description="How much money depends on it")
    operational: Rating = Field(description="How much daily work depends on it")
    objectives: Rating = Field(description="How much it serves the company's objectives")
    benefit: Words = Field(description="What is expected from it. An expectation, not a promise")
    due_in_days: Annotated[int, Field(ge=1, le=365)]
    needs_approval: bool = Field(
        description="True if it needs a yes from the CEO. Always if money of any weight depends"
        " on it"
    )


class Executive(BaseModel):
    """The weekly executive report. Imboni adds the figures, the pending approvals, the
    departments without a report and the order of the recommendations."""

    headline: Title = Field(description="The one thing to know, in one line")
    summary: Annotated[str, text(4000, 1)] = Field(
        description="Executive summary. Lead with what needs a decision, and say if the picture is"
        " incomplete"
    )
    performance: Lines = Field(description="How the company did, on the figures you were given")
    departments: Annotated[list[DepartmentPart], Field(max_length=60)] = Field(
        description="One for each submitted report, none for a missing one"
    )
    not_covered: Annotated[list[NotCovered], Field(max_length=60)] = Field(
        description="One for each missing report"
    )
    issues: Concerns = Field(description="Outstanding issues and risks across the company")
    decisions: Lines = Field(description="What waits for the CEO")
    inconsistencies: Links = Field(
        description="Where reports contradict each other or the records. Say what each one says"
    )
    recommendations: Annotated[list[Proposal], Field(max_length=15)]


def score(one: Proposal) -> int:
    """0 to 15. Urgency counts twice. The same points for everyone, whoever wrote them."""
    return (
        2 * _POINTS[one.urgency]
        + _POINTS[one.financial]
        + _POINTS[one.operational]
        + _POINTS[one.objectives]
    )


def priority(one: Proposal) -> Priority:
    points = score(one)
    return "high" if points >= 9 else "medium" if points >= 5 else "low"


def ranked(found: list[Proposal]) -> list[Proposal]:
    """Most important first. With the same points, the more urgent and then the more costly one."""
    return sorted(
        found, key=lambda p: (score(p), _POINTS[p.urgency], _POINTS[p.financial]), reverse=True
    )


def wrong_with_executive(body: Executive, facts: Facts) -> list[str]:
    known = {f.ref: f for f in facts.items}
    reports = {f.ref for f in facts.of("reports")}
    absent = {f.ref for f in facts.of("absent")}
    lines: list[tuple[str, Any]] = [
        (name, line)
        for name in ("performance", "issues", "decisions", "inconsistencies")
        for line in getattr(body, name)
    ]
    lines += [(f"departments {p.report}", line) for p in body.departments for line in p.points]
    problems = []
    for name, line in [*lines, *(("recommendations", r) for r in body.recommendations)]:
        if unknown := [r for r in line.refs if r not in known]:
            problems.append(f"{name} cites {', '.join(unknown)}, which doesn't exist.")
    covered = [p.report for p in body.departments]
    if wrong := sorted(set(covered) - reports):
        problems.append(f"departments: {', '.join(wrong)} didn't submit a report.")
    if left := sorted(reports - set(covered)):
        problems.append(f"departments: {', '.join(left)} isn't covered yet.")
    if len(covered) != len(set(covered)):
        problems.append("departments: write one part for each report.")
    if {g.department for g in body.not_covered} != absent:
        named = ", ".join(sorted(absent)) or "none"
        problems.append(f"not_covered: name exactly the missing reports: {named}.")
    if problems:
        return problems
    for name, line in lines:
        if isinstance(line, Line):
            about = f"{name}: “{line.text[:60]}”"
            problems += wrong_with_line(about, line, [known[r] for r in line.refs])
    for part in body.departments:
        for line in part.points:
            if any(r.partition(".")[0] != part.report for r in line.refs):
                problems.append(f"departments {part.report}: cite only that report's evidence.")
        own = [f for f in facts.items if f.ref.partition(".")[0] == part.report]
        if invented := numbers(part.summary) - known_numbers(own):
            figures = ", ".join(sorted(invented))
            problems.append(f"departments {part.report}: the report doesn't hold {figures}.")
    for one in body.recommendations:
        name = f"recommendations: “{one.action[:60]}”"
        if one.department not in reports | absent:
            problems.append(f"{name}: {one.department} isn't a department.")
        if all(known[r].group == "objectives" for r in one.refs):
            problems.append(f"{name} cites nothing that speaks for it.")
        used = [known[r] for r in one.refs]
        if invented := numbers(f"{one.action} {one.reason}") - known_numbers(used):
            problems.append(
                f"{name} has {', '.join(sorted(invented))}, which isn't in its evidence. Cite where"
                " it is from, or move it to the assumptions."
            )
        if one.financial in ("medium", "high") and not one.needs_approval:
            problems.append(f"{name}: with that much money in it, it needs approval.")
    if absent and not any(r in absent for d in body.issues for r in d.refs):
        problems.append("issues: name the incomplete coverage and cite the missing reports.")
    told = " ".join(facts.gaps)
    return problems + loose_numbers(f"{body.headline} {body.summary}", facts, told)
