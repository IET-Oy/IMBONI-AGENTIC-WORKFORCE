"""What a custom schedule does and when, as people save it, and the same in words."""

from datetime import date
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from imboni.core.fields import LongText, Title, text
from imboni.core.permissions import Permission
from imboni.modules.tasks.service import TaskPriority
from imboni.modules.tenancy.calendar import DayOff, Every, Timing
from imboni.modules.workflows.graph import EventKind

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
EVENTS: dict[str, str] = {
    "task.created": "a task is created",
    "task.completed": "a task is done",
    "task.overdue": "a task is overdue",
    "document.ready": "a document can be read",
    "approval.decided": "an approval is decided",
}
Period = Literal["day", "week", "month", "quarter"]


class ScheduleTime(BaseModel):
    kind: Literal["time"]
    every: Every
    at: Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
    weekdays: Annotated[list[Annotated[int, Field(ge=1, le=7)]], Field(max_length=7)] = []
    day_of_month: Annotated[int, Field(ge=1, le=28)] = 1
    every_days: Annotated[int, Field(ge=2, le=365)] = 2
    starts_on: date | None = None
    day_off: DayOff = "skip"

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if self.every == "week" and not self.weekdays:
            raise ValueError("Choose at least one day of the week")
        if self.every == "days" and self.starts_on is None:
            raise ValueError("Say from which day the days are counted")
        if self.every == "hour" and self.day_off == "next":
            raise ValueError("Something hourly can't move to the next working day")
        return self

    def timing(self) -> Timing:
        return Timing(**self.model_dump(exclude={"kind"}))


class ScheduleEvent(BaseModel):
    kind: Literal["event"]
    event: EventKind


class ScheduledTask(BaseModel):
    """For an AI employee the work starts at once. A person is told about the task."""

    kind: Literal["task"]
    title: Title
    description: LongText = ""
    priority: TaskPriority = "normal"
    department_id: UUID | None = None
    assignee_member_id: UUID | None = None
    assignee_agent_id: UUID | None = None
    # After the day it is made. Moved on to a working day.
    due_in_days: Annotated[int, Field(ge=0, le=365)] | None = None

    @model_validator(mode="after")
    def _one_assignee(self) -> Self:
        if (self.assignee_member_id is None) == (self.assignee_agent_id is None):
            raise ValueError("Choose one person or one AI employee for the task")
        return self


class ScheduledReport(BaseModel):
    """Company activity of the last whole day, week, month or quarter."""

    kind: Literal["report"]
    period: Period


class ScheduledCheck(BaseModel):
    """Goes through the AI employees and says which ones need a person. Uses no AI."""

    kind: Literal["agent_check"]


class SaveSchedule(BaseModel):
    name: Annotated[str, text(120, 2)]
    trigger: Annotated[ScheduleTime | ScheduleEvent, Field(discriminator="kind")]
    action: Annotated[ScheduledTask | ScheduledReport | ScheduledCheck, Field(discriminator="kind")]
    # Who hears of a report or a check. Nobody chosen: the person it works for.
    tell: Annotated[list[UUID], Field(max_length=20)] = []
    # If Imboni stood still at the time: do it once afterwards, or leave it out.
    if_missed: Literal["run", "skip"] = "run"
    max_retries: Annotated[int, Field(ge=0, le=5)] = 3

    @model_validator(mode="after")
    def _not_by_event(self) -> Self:
        if self.trigger.kind == "event" and self.action.kind != "task":
            raise ValueError("An event can only make a task")
        return self


NEEDS: dict[str, tuple[Permission, ...]] = {
    "task": (Permission.TASKS_CREATE, Permission.TASKS_READ),
    "report": (Permission.REPORTS_CREATE, Permission.REPORTS_READ),
    "agent_check": (Permission.AGENTS_READ, Permission.EXECUTIONS_READ),
}


def needs(plan: SaveSchedule) -> set[Permission]:
    """Besides the right to manage workflows, which schedules share."""
    found = {Permission.WORKFLOWS_MANAGE, *NEEDS[plan.action.kind]}
    if isinstance(plan.action, ScheduledTask):
        if plan.action.assignee_agent_id:
            found.add(Permission.EXECUTIONS_START)
        if isinstance(plan.trigger, ScheduleEvent):
            subject = plan.trigger.event.split(".")[0]
            found.add(Permission(f"{subject}s.read"))
    return found


# In words ------------------------------------------------------------------------------------


def _and(words: list[str]) -> str:
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def when(kind: str, d: dict[str, Any]) -> str:
    if kind == "daily_reports":
        on = "Monday to Friday" if len(d["days"]) == 5 else _and([DAYS[n - 1] for n in d["days"]])
        return f"{on} at {d['at']}, not on days off"
    if kind == "weekly_reports":
        return f"Every {DAYS[d['days'][0] - 1]} at {d['at']}"
    if kind == "information":
        return "Every working morning"
    if kind == "workflow":
        if d.get("event"):
            return f"When {EVENTS[d['event']]}"
        node = d.get("schedule")
        if not node:
            return "Started by hand"
        return _time({**node, "day_off": "skip" if node.get("working_days_only") else "run"})
    trigger = d["trigger"]
    return _time(trigger) if trigger["kind"] == "time" else f"When {EVENTS[trigger['event']]}"


def _time(t: dict[str, Any]) -> str:
    match t["every"]:
        case "hour":
            said = f"Every hour at {t['at'][3:]} minutes past"
        case "week":
            said = f"Every {_and([DAYS[n - 1] for n in sorted(t['weekdays'])])} at {t['at']}"
        case "month":
            said = f"On day {t['day_of_month']} of every month at {t['at']}"
        case "quarter":
            said = f"On day {t['day_of_month']} of every quarter at {t['at']}"
        case "days":
            said = f"Every {t['every_days']} days from {t['starts_on']} at {t['at']}"
        case _:
            said = f"Every day at {t['at']}"
    ends = {"skip": ", not on days off", "next": ", or the next working day"}
    return said + ends.get(t["day_off"], "")


def what(kind: str, d: dict[str, Any]) -> str:
    fixed = {
        "daily_reports": "Every department's manager writes a daily report",
        "weekly_reports": "Every department's manager writes a weekly report, and the Chief of"
        " Staff sums them up",
        "information": "Looks for missing information, asks for it, reminds and passes on",
        "workflow": "Starts a workflow",
    }
    if kind in fixed:
        return fixed[kind]
    action = d["action"]
    if action["kind"] == "task":
        return f"Makes the task “{action['title']}”"
    if action["kind"] == "report":
        return f"Makes a report on the company's activity in the last {action['period']}"
    return "Checks the AI employees"
