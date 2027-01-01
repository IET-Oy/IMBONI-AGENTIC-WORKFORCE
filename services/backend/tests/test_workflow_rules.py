"""The parts of workflows that need no database: the graph, values, schedules and addresses."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from imboni.adapters.webhooks import BadAddress, Target, Webhooks, host_of, is_public
from imboni.core.errors import AppError
from imboni.modules.tenancy.calendar import Calendar
from imboni.modules.workflows import values
from imboni.modules.workflows.graph import Graph, ScheduleNode, find_problems
from imboni.modules.workflows.schedule import next_due


def node(kind, node_id=None, **more):
    return {"id": node_id or kind, "type": kind, "name": (node_id or kind).title(), **more}


def line(source, target, port="next"):
    return {"source": source, "target": target, "port": port}


def problems(nodes, edges):
    found = find_problems(Graph.model_validate({"nodes": nodes, "edges": edges}))
    return [(p.node_id, p.message) for p in found]


def test_a_finished_graph_has_no_problems():
    nodes = [
        node("start", fields=[{"key": "amount", "label": "Amount"}]),
        node("condition", rules=[{"value": "{{start.amount}}", "compare": "5"}]),
        node("end"),
    ]
    edges = [line("start", "condition"), line("condition", "end", "yes")]
    assert problems(nodes, [*edges, line("condition", "end", "no")]) == []
    assert problems(nodes, edges) == [("condition", "“No” isn't connected to a next step.")]


def test_mistakes_in_the_shape_are_found():
    start, end = node("start"), node("end")
    assert (None, "Add one start, schedule or event.") in problems([end], [])
    assert (None, "Keep only one trigger.") in problems([start, node("schedule"), end], [])
    assert (None, "Add an End step.") in problems([start], [])
    lost = problems([start, end, node("delay")], [line("start", "end"), line("delay", "end")])
    assert lost == [("delay", "Nothing leads to this step.")]
    back = [line("start", "delay"), line("delay", "other"), line("other", "delay")]
    found = problems([start, end, node("delay"), node("delay", "other")], back)
    assert "part of a loop" in str(found)
    wrong = problems([start, end], [line("start", "end"), line("end", "start")])
    assert "leads nowhere" in str(wrong)
    into = problems([start, node("delay"), end], [line("start", "delay"), line("delay", "start")])
    assert "can't follow another step" in str(into)


def test_values_must_come_from_an_earlier_step():
    def with_message(text):
        nodes = [node("start"), node("notification", message=text), node("end")]
        return problems(nodes, [line("start", "notification"), line("notification", "end")])

    assert with_message("Run {{run.id}}") == []
    assert "no value" in str(with_message("{{run.secret}}"))
    assert "doesn't come before" in str(with_message("{{end.message}}"))
    assert "doesn't come before" in str(with_message("{{nowhere.message}}"))
    assert "no value called" in str(with_message("{{start.amount}}"))


def test_unfinished_steps_say_what_is_missing():
    steps = {
        "ai_agent": "Choose an AI employee.",
        "delegate": "Choose who passes the work on.",
        "task": "Give the task a title.",
        "integration": "Choose a connection.",
        "transform": "Add at least one value.",
        "notification": "Write the message.",
        "approval": "Write the question to decide.",
        "condition": "Add at least one rule.",
    }
    for kind, message in steps.items():
        assert (kind, message) in problems([node(kind)], [])
    waits = node("task", title="Count", assignee_agent_id=str(uuid4()))
    assert "wait for ever" in str(problems([waits], []))
    assert "wait for ever" not in str(problems([{**waits, "wait": False}], []))


def test_filled_in_values_are_never_read_again():
    known = {"a": {"x": "{{b.secret}}", "n": None}, "b": {"secret": "42"}}
    assert values.fill("[{{ a.x }}] [{{a.n}}] [{{c.d}}]", known) == "[{{b.secret}}] [] []"


@pytest.mark.parametrize(
    ("operation", "value", "argument", "expected"),
    [
        ("add", "0.1", "0.2", "0.3"),
        ("subtract", "5", "7", "-2"),
        ("multiply", "1 000", "1.24", "1240"),
        ("divide", "1", "8", "0.125"),
        ("round", "2.345", "1", "2.3"),
        ("uppercase", "ab", "", "AB"),
        ("shorten", "abcdef", "3", "abc"),
        ("add_days", "2027-02-27", "2", "2027-03-01"),
    ],
)
def test_calculations(operation, value, argument, expected):
    assert values.change(operation, value, argument) == expected


@pytest.mark.parametrize(
    ("operation", "value", "argument"),
    [
        ("divide", "1", "0"),
        ("divide", "0", "0"),
        ("add", "ten", "1"),
        ("add", "NaN", "1"),
        ("add_days", "soon", "1"),
        ("add_days", "2027-01-01", "99999999"),
    ],
)
def test_calculations_that_make_no_sense_are_refused(operation, value, argument):
    with pytest.raises(AppError):
        values.change(operation, value, argument)


def test_comparisons():
    assert values.holds("10", "greater_than", "9")
    assert not values.holds("Yes ", "not_equals", "yes")
    assert values.holds("A signed offer", "contains", "SIGNED")
    assert values.holds("", "is_empty", "")
    with pytest.raises(AppError):
        values.holds("many", "less_than", "9")


def due(after, zone="Europe/Helsinki", days=(1, 2, 3, 4, 5), **more):
    schedule = ScheduleNode.model_validate(node("schedule", **more))
    found = next_due(schedule, datetime.fromisoformat(after), Calendar(zone, days))
    return found.astimezone(UTC).strftime("%m-%d %H:%M")


def test_schedules_follow_the_companys_own_clock():
    assert due("2026-12-30T06:59:00+00:00", at="09:00") == "12-30 07:00"
    assert due("2026-12-30T07:00:00+00:00", at="09:00") == "12-31 07:00"
    assert due("2026-07-01T12:00:00+00:00", at="09:00") == "07-02 06:00"
    # A Friday evening, and only on working days.
    assert due("2027-01-01T20:00:00+00:00", working_days_only=True) == "01-04 07:00"
    assert due("2027-01-01T20:00:00+00:00", every="week", weekdays=[3]) == "01-06 07:00"
    assert due("2027-01-15T20:00:00+00:00", every="month", day_of_month=15) == "02-15 07:00"
    assert due("2027-01-01T20:10:00+00:00", every="hour", at="00:15") == "01-01 20:15"
    assert due("2027-01-01T20:15:00+00:00", every="hour", at="00:15") == "01-01 21:15"
    assert due("2027-01-01T20:10:00+00:00", zone="Asia/Kolkata", every="hour") == "01-01 20:30"


def test_schedules_when_the_clock_changes():
    # 03:30 doesn't exist on 28 March 2027 in Finland, and occurs twice on 31 October.
    assert due("2027-03-27T12:00:00+00:00", at="03:30") == "03-28 01:30"
    first = due("2027-10-30T12:00:00+00:00", at="03:30")
    assert first == "10-31 00:30"
    assert due("2027-10-31T00:30:00+00:00", at="03:30") == "11-01 01:30"
    with pytest.raises(AppError):
        due("2027-01-01T00:00:00+00:00", every="week", weekdays=[7], working_days_only=True)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/x",
        "https://localhost/x",
        "https://127.0.0.1/x",
        "https://[::1]/x",
        "https://user:pass@example.com/x",
        "https://example.com:8443/x",
        "https://db.internal/x",
        "ftp://example.com",
        "nonsense",
    ],
)
def test_addresses_that_are_not_public_are_refused(url):
    with pytest.raises(BadAddress):
        host_of(url)


def test_only_public_networks_are_reached():
    assert host_of("https://n8n.example.com/webhook/abc?x=1") == "n8n.example.com"
    assert is_public("93.184.216.34") and is_public("2606:4700::1111")
    private = ["10.0.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1"]  # noqa: S104
    private += ["::1", "fe80::1", "fd00::1", "::ffff:10.0.0.1", "64:ff9b::a00:1", "2002:a00:1::"]
    assert [a for a in private if is_public(a)] == []


async def _send(monkeypatch, answer):
    async def lookup(*_, **__):
        return [(2, 1, 6, "", (address, 443)) for address in answer]

    monkeypatch.setattr("asyncio.base_events.BaseEventLoop.getaddrinfo", lookup)
    return await Webhooks().send(Target("https://hook.example.com/x", "k"), "1", {})


def test_a_public_name_that_leads_inside_is_refused(monkeypatch):
    import asyncio

    for answer in (["10.0.0.5"], ["93.184.216.34", "169.254.169.254"], []):
        sent = asyncio.run(_send(monkeypatch, answer))
        assert (sent.outcome, sent.status) == ("refused", 0)
        assert "public address" in sent.message
