import { describe as group, expect, test } from "vitest";
import { inOrder } from "@/components/departments";
import { cleanProfile, cropOf, EMPTY_PROFILE, splitMentions, suggestHashtag } from "./agent-profile";
import { scale } from "@ui/day-chart";
import { smooth } from "@ui/smooth";
import { money, toMicros } from "./ai";
import { ApiError, unwrap, type AuditEntry, type Department } from "./api/client";
import { toDrafts, toFields } from "./records";
import { ACTIONS, changes, describe, describeValue } from "./labels";
import { amountOf, duration } from "./governance";
import { figure, kpiTarget, movement } from "./performance";
import { cents, historyLines, perMonth, trend, yearlySaving } from "@ui/billing";
import { formatBytes, formatDay } from "@ui/format";
import { safePath } from "@ui/safe-path";
import { startOfDay } from "@ui/time";

group("safePath", () => {
  test("keeps paths on this site", () => {
    expect(safePath("/invite?token=abc")).toBe("/invite?token=abc");
  });
  test.each(["https://evil.test", "//evil.test", "/\\evil.test", "/\t/evil.test", "javascript:alert(1)", "", null])(
    "refuses %j", (value) => expect(safePath(value)).toBe("/"),
  );
});

group("Chief of Staff in the audit log", () => {
  const entry = (action: string, target_label: string | null, details = {}) => ({ action, target_label, details }) as AuditEntry;
  test("actions read as sentences", () => {
    expect(describe(entry("initiative.started", "Win the Kamau project"))).toBe("asked the Chief of Staff for Win the Kamau project");
    expect(describe(entry("initiative.report_accepted", "Kamau"))).toBe("accepted the report on Kamau");
  });
});

group("startOfDay", () => {
  test.each([
    ["2026-07-01", "UTC", 0, "2026-07-01T00:00:00.000Z"],
    ["2026-07-01", "Africa/Nairobi", 0, "2026-06-30T21:00:00.000Z"],
    ["2026-07-01", "Asia/Kathmandu", 0, "2026-06-30T18:15:00.000Z"],
    ["2026-07-01", "Africa/Nairobi", 1, "2026-07-01T21:00:00.000Z"],
    // The day after New York's clocks change on 8 March 2026.
    ["2026-03-08", "America/New_York", 0, "2026-03-08T05:00:00.000Z"],
    ["2026-03-08", "America/New_York", 1, "2026-03-09T04:00:00.000Z"],
  ])("%s in %s plus %i", (day, zone, add, expected) => {
    expect(startOfDay(day, zone, add)).toBe(expected);
  });
  test("ignores an unreadable date", () => expect(startOfDay("nope", "UTC")).toBeUndefined());
});

group("unwrap", () => {
  test("a failed response is never treated as success", async () => {
    const failed = Promise.resolve({
      error: { error: { code: "last_owner", message: "Needs an owner." } },
      response: new Response(null, { status: 409 }),
    });
    await expect(unwrap(failed)).rejects.toEqual(new ApiError("Needs an owner.", "last_owner", 409));
  });
  test("an unreadable failure still fails", async () => {
    const failed = Promise.resolve({ error: "<html>", response: new Response(null, { status: 502 }) });
    await expect(unwrap(failed)).rejects.toMatchObject({ status: 502 });
  });
});

group("audit wording", () => {
  const entry = { action: "member.role_changed", target_label: "a@b.co", details: { from: "Employee", to: "Supervisor" } } as unknown as AuditEntry;
  test("describes a role change", () => {
    expect(describe(entry)).toBe("changed the role of a@b.co");
    expect(changes(entry)).toEqual(["Employee → Supervisor"]);
  });
  test("describes changed settings", () => {
    const details = { working_days: { from: [1, 2], to: [1, 7] }, work_start: { from: "09:00:00", to: "08:30:00" } };
    expect(changes({ ...entry, action: "workspace.updated", details })).toEqual([
      "Working days: Mon, Tue → Mon, Sun", "Day starts: 09:00 → 08:30",
    ]);
  });
  test("shows an unknown action rather than hiding it", () => {
    expect(describe({ ...entry, action: "thing.happened" })).toBe("thing.happened a@b.co");
  });
  test("leaves out empty lists and names empty values", () => {
    const details = { added: ["audit.read"], removed: [], department_name: { from: null, to: "Sales" } };
    expect(changes({ ...entry, action: "role.updated", details })).toEqual(["Added: audit.read", "Department: none → Sales"]);
  });
});

group("formatting", () => {
  test.each([[0, "0 B"], [1023, "1023 B"], [1024, "1 KB"], [1_572_864, "1.5 MB"], [524_288_000, "500 MB"]])(
    "%i bytes", (bytes, text) => expect(formatBytes(bytes)).toBe(text),
  );
  test("a due date is never shifted by a timezone", () => expect(formatDay("2026-03-01")).toBe("1 Mar 2026"));
});

group("AI employee profiles", () => {
  test.each([["Money & Tax Bot", "money_tax_bot"], ["Élodie", "elodie"], ["7 Seas", "seas"], ["…", ""], ["x".repeat(40), "x".repeat(30)]])(
    "%s suggests #%s", (name, tag) => expect(suggestHashtag(name)).toBe(tag),
  );
  test("crops a centred square, and stays inside when zoomed into a corner", () => {
    expect(cropOf({ width: 200, height: 100 }, 1, 0.5, 0.5)).toEqual({ left: 0.25, top: 0, width: 0.5 });
    expect(cropOf({ width: 200, height: 100 }, 2, 1, 1)).toEqual({ left: 0.75, top: 0.5, width: 0.25 });
  });
  test("links only the hashtags the server recognised", () => {
    const mention = { hashtag: "nia" };
    expect(splitMentions("Ask #Nia, not #nobody or a#nia", [mention])).toEqual(["Ask ", { text: "#Nia", mention }, ", not ", "#nobody", " or a#nia"]);
    expect(splitMentions("plain", [])).toEqual(["plain"]);
  });
  test("empty lines and rows are left out when saving", () => {
    const saved = cleanProfile({ ...EMPTY_PROFILE, hashtag: "#Nia", skills: ["Maths", " ", ""], kpis: [{ name: "", target: "", period: "monthly", direction: "at_least", unit: "" }] });
    expect([saved.hashtag, saved.skills, saved.kpis]).toEqual(["Nia", ["Maths"], []]);
  });
  test("history shows lists and targets in words", () => {
    expect(describeValue([{ name: "Speed", target: "1 day", period: "weekly" }])).toBe("Speed: 1 day (weekly)");
    expect(describeValue([])).toBe("none");
  });
});

group("department order", () => {
  test("parts follow their department, and an orphan stays visible", () => {
    const make = (id: string, parent_id: string | null) => ({ id, parent_id }) as Department;
    const order = inOrder([make("b", null), make("a1", "a"), make("a", null), make("x", "hidden")]);
    expect(order.map(({ department, depth }) => `${department.id}${depth}`)).toEqual(["b0", "a0", "a11", "x0"]);
  });
});

group("AI costs and charts", () => {
  test.each([[0, "$0.00"], [12, "under $0.0001"], [8400, "$0.0084"], [1_250_000, "$1.25"], [20_000_000, "$20.00"]])(
    "%i millionths read as %s", (micros, text) => expect(money(micros)).toBe(text),
  );
  test("an amount typed in dollars is stored exactly", () => expect(toMicros(0.07)).toBe(70_000));
  test.each([[0, 1], [3, 3], [7, 8], [130, 150], [84_000, 100_000]])("a highest value of %i gets a scale to %i", (highest, top) => {
    const { top: found, ticks } = scale(highest);
    expect(found).toBe(top);
    expect(ticks.length).toBeLessThanOrEqual(5);
    expect(ticks.at(-1)).toBe(0);
  });
});

group("performance figures", () => {
  test.each([
    [null, "%", "–"], [0, "", "0"], [66.666, "%", "66.7%"], [0.5, "hours", "30 min"], [1.25, "hours", "1.3 h"], [72, "hours", "3 days"],
    [0.0123, "USD", "$0.0123"], [12, "visits", "12 visits"],
  ])("%s %s reads as %s", (value, unit, text) => expect(figure(value, unit)).toBe(text));
  const measure = { code: "failure_rate", unit: "%", better: "lower", value: 10, before: 20 } as const;
  test("a movement says whether it is better, except for spending", () => {
    expect(movement(measure)).toEqual({ text: "Down from 20%, better", tone: "good" });
    expect(movement({ ...measure, better: "higher" })?.tone).toBe("bad");
    expect(movement({ ...measure, code: "ai_cost", unit: "USD" })).toEqual({ text: "Down from $20.00", tone: "neutral" });
    expect(movement({ ...measure, value: 20 })?.text).toBe("No change");
    expect(movement({ ...measure, value: null })?.text).toBe("Was 20%");
    expect(movement({ ...measure, before: null })).toBeUndefined();
  });
  test("a target is a number with its unit, or words", () => {
    const kpi = { name: "Speed", target: "Happy people", period: "monthly", direction: "at_most", unit: "" } as const;
    expect(kpiTarget(kpi)).toBe("Happy people");
    expect(kpiTarget({ ...kpi, goal: 2, measure: "response_hours" })).toBe("At most 2 hours");
    expect(kpiTarget({ ...kpi, goal: 95, direction: "at_least", unit: "%" })).toBe("At least 95%");
  });
  test("the axis works for cents too", () => expect(scale(0.03).ticks.map((t) => Number(t.toFixed(4)))).toEqual([0.03, 0.02, 0.01, 0]));
});

group("governance", () => {
  test("amounts and lengths of time", () => {
    expect(amountOf({ amount: "1200.00", currency: "EUR" })?.replaceAll(/\s/g, " ")).toBe("EUR 1,200.00");
    expect(amountOf({ amount: null, currency: null })).toBeUndefined();
    expect([duration(72), duration(1), duration(30)]).toEqual(["3 days", "1 hour", "30 hours"]);
  });
  test("every new action has words", () => {
    for (const action of ["message.sent", "tool.refused", "run.planned", "approval.changes_requested", "autonomy_rule.saved", "kpi_result.recorded"]) expect(ACTIONS[action]).toBeTruthy();
  });
});

group("money and subscriptions", () => {
  test("amounts keep their currency and their cents", () => {
    expect(cents(123456, "EUR")).toBe("€1,234.56");
    expect(cents(0, "KES")).toMatch(/KES.0\.00/);
  });
  test("a yearly price is compared with twelve months", () => {
    expect(perMonth(12000, "year")).toBe(1000);
    expect(yearlySaving(1000, 10000)).toBe(17);
    expect(yearlySaving(1000, 12000)).toBe(0);
    expect(yearlySaving(null, 12000)).toBe(0);
  });
  test("the history reads as sentences", () => {
    expect(historyLines({ status: { from: "trialing", to: "active" }, price_cents: { from: null, to: 1000 }, cancel_at_period_end: { from: false, to: true } }))
      .toEqual(["Status: Trial → Active", "Price: none → 10.00", "Ends with the period: no → yes"]);
  });
  test("a day without a record counts as none for events, and stays out for levels", () => {
    const rows = [{ metric: "agent_runs", day: "2026-12-29", quantity: 3 }, { metric: "storage_bytes", day: "2026-12-30", quantity: 5 }];
    expect(trend(rows, "agent_runs", 3, "2026-12-30")).toEqual([
      { day: "2026-12-28", quantity: 0 }, { day: "2026-12-29", quantity: 3 }, { day: "2026-12-30", quantity: 0 },
    ]);
    expect(trend(rows, "storage_bytes", 3, "2026-12-30")).toEqual([{ day: "2026-12-30", quantity: 5 }]);
  });
});

group("smooth lines", () => {
  test("it goes through every point", () => expect(smooth([[0, 5], [10, 5], [20, 0]])).toBe("M0,5C3.33,5 6.67,5 10,5C13.33,5 16.67,1.67 20,0"));
  test("nothing to draw", () => expect([smooth([]), smooth([[1, 2]])]).toEqual(["", "M1,2"]));
  test("a peak is not drawn higher than it is", () => {
    const heights = [...smooth([[0, 0], [1, 9], [2, 0], [3, 1]]).matchAll(/,(-?[\d.]+)/g)].map((m) => Number(m[1]));
    expect([Math.min(...heights), Math.max(...heights)]).toEqual([0, 9]);
  });
});

group("fields of a list of records", () => {
  test("keeps the key of a field whose name changes, and gives new fields their own", () => {
    const [price] = toDrafts([{ key: "price", name: "Price", kind: "number", required: true, options: [] }]);
    const fresh = { id: "x", key: "", kind: "choice" as const, required: false, options: " Open \n\nPaid" };
    const fields = toFields([{ ...price!, name: "Net price" }, { ...fresh, name: "Price" }, { ...fresh, name: "2. Über-Prüfung" }, { ...fresh, name: "数量" }]);
    expect(fields.map((field) => field.key)).toEqual(["price", "price_2", "uber_prufung", "field"]);
    expect(fields[0]!.name).toBe("Net price");
    expect(fields[1]!.options).toEqual(["Open", "Paid"]);
  });
});
