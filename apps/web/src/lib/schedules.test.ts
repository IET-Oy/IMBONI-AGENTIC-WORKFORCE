import { describe, expect, it } from "vitest";
import { place } from "@/components/notifications";
import type { Notification, ScheduleRun } from "./api/client";
import { resultOf, setUpAt, told } from "./schedules";

const run = (more: Partial<ScheduleRun>) => ({ kind: "custom", workflow_run_id: null, task_id: null, execution_id: null, report_id: null, report_date: null, report_period: null, ...more }) as ScheduleRun;
const news = (more: Partial<Notification>) => ({ kind: "custom_report", execution_id: null, initiative_id: null, task_id: null, workflow_run_id: null, information_request_id: null, channel_id: null, approval_id: null, report_id: null, schedule_run_id: null, ...more }) as Notification;

describe("schedules", () => {
  it("leads to what came of an execution", () => {
    expect(resultOf(run({ task_id: "t", execution_id: "e" }))?.path).toBe("work/e");
    expect(resultOf(run({ task_id: "t" }))?.path).toBe("tasks/t");
    expect(resultOf(run({ report_period: "day", report_date: "2027-01-04" }))?.path).toBe("daily?day=2027-01-04");
    expect(resultOf(run({}))).toBeUndefined();
  });
  it("says where a built-in schedule is set up", () => {
    expect(setUpAt({ kind: "workflow", workflow_id: "w" })).toBe("workflows/w");
    expect(setUpAt({ kind: "custom", workflow_id: null })).toBeUndefined();
  });
  it("counts who was told", () => {
    expect(told({ told: 0, emails_sent: 0, emails_waiting: 0, emails_failed: 0 })).toBe("Nobody had to be told");
    expect(told({ told: 2, emails_sent: 1, emails_waiting: 0, emails_failed: 1 })).toBe("2 notifications. Emails: 1 sent, 1 not delivered");
  });
});

describe("the place of a notification", () => {
  it("is never a page that doesn't exist", () => {
    expect(place(news({ report_id: "r", schedule_run_id: "s" }))).toBe("reports/r");
    expect(place(news({ kind: "approval_needed", approval_id: "a", execution_id: "e" }))).toBe("approvals/a");
    expect(place(news({ kind: "agent_message", channel_id: "c" }))).toBe("messages?channel=c");
    expect(place(news({ kind: "schedule_failed", schedule_run_id: "s" }))).toBe("schedules?tab=runs");
    expect(place(news({ kind: "agents_attention", schedule_run_id: "s" }))).toBe("agents");
  });
});
