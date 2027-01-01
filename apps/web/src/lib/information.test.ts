import { expect, test } from "vitest";
import { often, toRequirement } from "./information";

const values = (given: Record<string, string>) => ({
  text: (key: string) => given[key] ?? "", id: (key: string) => given[key] || null, number: (key: string) => Number(given[key]), checked: (key: string) => key in given,
});
const form = { department_id: "d", title: "Receipt", due_days: "3", remind_every_days: "", escalate_after_days: "2", escalate_to: "ceo", use: "activity", words: " VAT \n\n", enabled: "on", "match.amount": "on", only_value: "Missing", update_value: "Attached", every_days: "9" };
const chosen = { kind: "record", register: "r", frequency: "monthly", only: "receipt", update: "receipt" } as const;

test("a file for an entry is compared with it and asked for when it happens", () => {
  const saved = toRequirement(values(form), chosen, ["amount", "date"]);
  expect(saved).toMatchObject({ frequency: "event", every_days: null, register_id: "r", register_use: null, only_value: "Missing", update_value: "Attached", remind_every_days: null, escalate_to: "ceo" });
  expect(saved.rules).toEqual({ words: ["VAT"], matches: ["amount"], person: false });
});

test("other kinds drop what only fits an entry", () => {
  const period = toRequirement(values(form), { ...chosen, kind: "period", frequency: "custom" }, ["amount"]);
  expect(period).toMatchObject({ frequency: "custom", every_days: 9, register_id: "r", register_use: "activity", only_field: null, update_field: null });
  expect(period.rules?.matches).toEqual([]);
  expect(toRequirement(values(form), { ...chosen, kind: "standing", frequency: "yearly" }, [])).toMatchObject({ register_id: null, register_use: null });
  expect(toRequirement(values({ ...form, use: "file" }), { ...chosen, kind: "period" }, []).register_id).toBeNull();
});

test("says how often", () => {
  expect(often({ frequency: "custom", every_days: 10 })).toBe("Every 10 days");
  expect(often({ frequency: "monthly", every_days: null })).toBe("Every month");
});
