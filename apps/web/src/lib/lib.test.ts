import { describe as group, expect, test } from "vitest";
import { ApiError, unwrap, type AuditEntry } from "./api/client";
import { changes, describe } from "./labels";
import { safePath } from "./safe-path";
import { startOfDay } from "./time";

group("safePath", () => {
  test("keeps paths on this site", () => {
    expect(safePath("/invite?token=abc")).toBe("/invite?token=abc");
  });
  test.each(["https://evil.test", "//evil.test", "/\\evil.test", "/\t/evil.test", "javascript:alert(1)", "", null])(
    "refuses %j", (value) => expect(safePath(value)).toBe("/"),
  );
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
  const entry = { action: "member.role_changed", target_label: "a@b.co", details: { from: "member", to: "admin" } } as unknown as AuditEntry;
  test("describes a role change", () => {
    expect(describe(entry)).toBe("changed the role of a@b.co");
    expect(changes(entry)).toEqual(["Member → Admin"]);
  });
  test("describes changed settings", () => {
    const details = { working_days: { from: [1, 2], to: [1, 7] }, work_start: { from: "09:00:00", to: "08:30:00" } };
    expect(changes({ ...entry, action: "workspace.updated", details })).toEqual([
      "Working days: Mon, Tue → Mon, Sun", "Day starts: 09:00 → 08:30",
    ]);
  });
  test("shows an unknown action rather than hiding it", () => {
    expect(describe({ ...entry, action: "agent.created" })).toBe("agent.created");
  });
});
