import { expect, test } from "vitest";
import { compared, count, placeOf, reportPlace, stateOf } from "./daily";

test("a report's state", () => {
  expect(stateOf({ status: "submitted", late: false }).text).toBe("Submitted");
  expect(stateOf({ status: "submitted", late: true })).toEqual({ text: "Late", tone: "warn" });
  expect(stateOf({ status: "missing", late: false }).tone).toBe("bad");
  expect(stateOf({ status: "writing", late: false }).text).toBe("Being written");
});

test("evidence leads to its record, or nowhere if it has no page", () => {
  expect(placeOf({ type: "task", id: "1" })).toBe("tasks/1");
  expect(placeOf({ type: "run", id: "2" })).toBe("work/2");
  expect(placeOf({ type: "workflow", id: "3" })).toBe("workflows/runs/3");
  expect(placeOf({ type: "system", id: "4" })).toBe("governance");
  expect(placeOf({ type: "company", id: "5" })).toBeUndefined();
  expect(placeOf({ type: "recommendation", id: "6" })).toBe("weekly/decisions?recommendation=6");
});

test("counting", () => {
  expect([count(1, "serious point"), count(2, "serious point")]).toEqual(["1 serious point", "2 serious points"]);
});

test("says how a figure moved, and nothing when one is unknown", () => {
  const figure = { unit: "", better: "higher" } as const;
  expect(compared({ ...figure, now: 5, before: 2 })).toEqual({ text: "Up by 3, better", tone: "good" });
  expect(compared({ ...figure, now: 5, before: 2, better: "lower" }).tone).toBe("bad");
  expect(compared({ ...figure, now: 50, before: 60.5, unit: "%", better: "neither" })).toEqual({ text: "Down by 10.5 points", tone: "neutral" });
  expect(compared({ ...figure, now: 5, before: null }).tone).toBe("neutral");
  expect(compared({ ...figure, now: 0, before: 0 }).text).toBe("No change");
});

test("opens an executive report on the page of its week", () => {
  const report = { id: "1", kind: "briefing", period: "week", round_id: "2", report_date: "2027-06-13" } as const;
  expect(reportPlace(report)).toBe("weekly?week=2");
  expect(reportPlace({ ...report, period: "day" })).toBe("daily?day=2027-06-13");
  expect(reportPlace({ ...report, kind: "department" })).toBe("weekly/1");
});
