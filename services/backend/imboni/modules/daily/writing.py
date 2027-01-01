"""What an AI employee writes in a daily report, and the checks that keep it to the facts.

A model can still judge something wrongly. It can't cite what isn't there, call something verified
without a record, claim an achievement from work that isn't finished, or bring in a figure that
no cited record holds."""

import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from imboni.core.fields import Title, text
from imboni.modules.daily.facts import Fact, Facts, Label

Ref = Annotated[str, text(40, 1)]
Refs = Annotated[
    list[Ref], Field(max_length=20, description="The references of the facts it rests on")
]
Words = Annotated[str, text(1000, 1)]


class Line(BaseModel):
    text: Words
    label: Label = Field(
        description="verified: the cited facts prove it. estimated: worked out or judged."
        " missing: there is no information. incomplete: only part of it is known. unverified: said"
        " by someone, not proven. outdated: the information is old."
    )
    refs: Refs


class Concern(Line):
    severity: Literal["low", "medium", "high"]


class Recommendation(BaseModel):
    text: Words = Field(description="One thing the CEO can say yes or no to")
    why: Words
    refs: Refs


Lines = Annotated[list[Line], Field(max_length=15)]
Concerns = Annotated[list[Concern], Field(max_length=15)]


class ReportBody(BaseModel):
    """Leave a list empty if there is nothing to say. Imboni adds the tasks in progress, the
    outstanding tasks, the KPIs and the pending approvals itself."""

    headline: Title = Field(description="The one thing to know, in one line")
    summary: Annotated[str, text(2000, 1)] = Field(description="The day in a few sentences")
    activities: Lines = Field(description="What was done. Each cites finished work")
    achievements: Lines = Field(description="Results and deliverables. Each cites finished work")
    opportunities: Lines
    performance: Lines = Field(description="What the KPIs show, and what explains them")
    problems: Concerns
    risks: Concerns
    missing_information: Lines = Field(description="What isn't known, and why")
    security: Lines = Field(
        description="Only if you were given security facts: status, checks, findings, incidents,"
        " unresolved risks and remediation that waits for approval. Otherwise empty"
    )
    decisions: Lines = Field(description="What only the CEO can decide")
    priorities: Lines = Field(description="For the next working day, most important first")
    recommendations: Annotated[list[Recommendation], Field(max_length=10)]


class WeeklyBody(ReportBody):
    """The same for a week, with what became of earlier decisions."""

    developments: Lines = Field(
        default=[], description="Important changes this week, inside or outside the company"
    )
    follow_up: Lines = Field(
        default=[],
        description="One line for each earlier decision you were given: what was done about it,"
        " with what result, and what is left. Cite its reference",
    )


class Link(BaseModel):
    text: Words
    refs: Annotated[list[Ref], Field(min_length=1, max_length=20)] = Field(
        description="The references of the reports it comes from"
    )


Links = Annotated[list[Link], Field(max_length=15)]


class Briefing(BaseModel):
    """The Chief of Staff's own words about the reports. It never stands in for one."""

    headline: Title = Field(description="The one thing to know, in one line")
    summary: Annotated[str, text(3000, 1)] = Field(description="Lead with what needs a decision")
    risks: Links
    decisions: Links
    recommendations: Links
    inconsistencies: Links = Field(
        description="Where reports contradict each other or the records. Say what each one says"
    )


# The checks --------------------------------------------------------------------------------------

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def numbers(words: str) -> set[str]:
    """Written the same way, however thousands and zeros are written."""
    found = set()
    for number in _NUMBER.findall(words):
        plain = re.sub(r",(?=\d{3}(?:\D|$))", "", number).replace(",", ".")
        if plain.count(".") == 1:
            plain = plain.rstrip("0").rstrip(".")
        found.add(plain.lstrip("0") or "0")
    return found


def known_numbers(facts: list[Fact], extra: str = "") -> set[str]:
    return numbers(" ".join(f"{f.ref} {f.label} {f.detail}" for f in facts) + " " + extra)


def _lines(body: ReportBody) -> list[tuple[str, Line]]:
    return [
        (name.replace("_", " "), line)
        for name in ReportBody.model_fields
        if isinstance(found := getattr(body, name), list)
        for line in found
        if isinstance(line, Line)
    ]


def wrong_with_line(name: str, line: Line, used: list[Fact], own: str = "") -> list[str]:
    """Verified means that what it cites proves it, and holds every figure in it."""
    if line.label != "verified":
        return []
    if not line.refs:
        return [f"{name} is called verified, but cites nothing."]
    problems = []
    if weak := [f"{f.ref} is {f.status}" for f in used if f.status != "verified"]:
        problems.append(f"{name} is called verified, but {', '.join(weak)}.")
    if invented := numbers(line.text) - known_numbers(used, f"{own} {len(line.refs)}"):
        problems.append(
            f"{name} has {', '.join(sorted(invented))}, which isn't in what it cites."
            " Cite where it is from, or call it estimated or unverified."
        )
    return problems


def _followed(body: WeeklyBody, facts: Facts) -> list[str]:
    earlier = {f.ref: f for f in facts.of("followups")}
    said = {r for line in body.follow_up for r in line.refs}
    problems = [
        f"follow_up: say what became of {ref} ({f.label[:80]})."
        for ref, f in earlier.items()
        if ref not in said
    ]
    if any(not earlier.keys() & set(line.refs) for line in body.follow_up):
        problems.append("follow_up is only for the earlier decisions you were given.")
    return problems


def wrong_with(body: ReportBody, facts: Facts, passages: dict[str, str]) -> list[str]:
    """What has to change before it can be submitted. The passages come from searches in this
    same piece of work: reference and text."""
    known = {f.ref: f for f in facts.items}
    problems = []
    cited = [(f"{n}: “{line.text[:60]}”", line.refs) for n, line in _lines(body)]
    cited += [(f"recommendations: “{r.text[:60]}”", r.refs) for r in body.recommendations]
    for name, refs in cited:
        if unknown := [r for r in refs if r not in known and r not in passages]:
            problems.append(f"{name} cites {', '.join(unknown)}, which doesn't exist.")
    if problems:
        return problems
    for section, line in _lines(body):
        name = f"{section}: “{line.text[:60]}”"
        used = [known[r] for r in line.refs if r in known]
        if section in ("activities", "achievements") and not any(f.done for f in used):
            problems.append(f"{name} cites nothing that is finished. Cite it, or leave it out.")
        own = " ".join(passages.get(r, "") for r in line.refs)
        problems += wrong_with_line(name, line, used, own)
    if isinstance(body, WeeklyBody):
        problems += _followed(body, facts)
    problems += loose_numbers(f"{body.headline} {body.summary}", facts, " ".join(passages.values()))
    if facts.counts.get("systems") is not None:
        problems += _security(body, facts)
    elif body.security:
        problems.append("security: you were given no security facts. Leave it empty.")
    return problems


def loose_numbers(words: str, facts: Facts, more: str) -> list[str]:
    totals = " ".join(map(str, [*facts.counts.values(), facts.overdue, facts.failed]))
    days = f"{facts.since:%Y-%m-%d} {facts.until:%Y-%m-%d}"
    allowed = known_numbers(facts.items, f"{totals} {days} {more}")
    if invented := numbers(words) - allowed:
        return [f"The headline or summary has {', '.join(sorted(invented))}, which no fact holds."]
    return []


def _security(body: ReportBody, facts: Facts) -> list[str]:
    if not body.security:
        return ["security: say what the state of security is, also if nothing happened."]
    internal = {f.ref for f in facts.of("internal")}
    if internal and not internal & {r for line in body.security for r in line.refs}:
        return [f"security: include CYRA's internal report and cite {', '.join(internal)}."]
    return []


def wrong_with_briefing(body: Briefing, facts: Facts) -> list[str]:
    known = {f.ref for f in facts.items}
    problems = []
    for name in ("risks", "decisions", "recommendations", "inconsistencies"):
        for link in getattr(body, name):
            if unknown := [r for r in link.refs if r not in known]:
                problems.append(f"{name}: there is no report {', '.join(unknown)}.")
    return problems + loose_numbers(f"{body.headline} {body.summary}", facts, " ".join(facts.gaps))
