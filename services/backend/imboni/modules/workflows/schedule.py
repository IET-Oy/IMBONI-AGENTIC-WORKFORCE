"""When the schedule of a workflow is due next, on the company's own calendar."""

from datetime import datetime

from imboni.modules.tenancy import calendar
from imboni.modules.tenancy.calendar import Calendar, Timing
from imboni.modules.workflows.graph import ScheduleNode


def next_due(node: ScheduleNode, after: datetime, days: Calendar) -> datetime:
    """Missed moments are not made up for."""
    return calendar.next_due(
        Timing(
            every=node.every,
            at=node.at,
            weekdays=node.weekdays,
            day_of_month=node.day_of_month,
            day_off="skip" if node.working_days_only else "run",
        ),
        after,
        days,
    )
