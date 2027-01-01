import { expect, test } from "vitest";
import { count, placeOf, stateOf } from "./daily";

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
  expect(placeOf({ type: "recommendation", id: "6" })).toBe("weekly/decisions?show=all#decision-6");
});

test("counting", () => {
  expect([count(1, "serious point"), count(2, "serious point")]).toEqual(["1 serious point", "2 serious points"]);
});
