"""When a schedule is due next, in the company's own time."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from imboni.core.errors import AppError
from imboni.modules.workflows.graph import ScheduleNode

NEVER = AppError(422, "never_due", "This schedule never happens on one of your working days.")


def next_due(
    node: ScheduleNode, after: datetime, timezone: str, working_days: list[int]
) -> datetime:
    """The first moment after `after`. Missed moments are not made up for. A time that a clock
    change skips happens an hour later, and one that occurs twice happens once."""
    zone = ZoneInfo(timezone)
    minute = int(node.at[3:])
    if node.every == "hour":
        # Hours are counted in UTC, so a clock change doesn't repeat or skip one.
        due = after.astimezone(UTC).replace(second=0, microsecond=0)
        due += timedelta(minutes=(minute - due.astimezone(zone).minute) % 60)
        for _ in range(24 * 14):
            if due > after and _fits(node, due.astimezone(zone), working_days):
                return due
            due += timedelta(hours=1)
        raise NEVER
    day = after.astimezone(zone).date()
    for _ in range(400):
        due = datetime.combine(day, time(int(node.at[:2]), minute), zone).astimezone(UTC)
        if due > after and _fits(node, datetime.combine(day, time(12), zone), working_days):
            return due
        day += timedelta(days=1)
    raise NEVER


def _fits(node: ScheduleNode, local: datetime, working_days: list[int]) -> bool:
    if node.working_days_only and local.isoweekday() not in working_days:
        return False
    if node.every == "week":
        return local.isoweekday() in node.weekdays
    return node.every != "month" or local.day == node.day_of_month
