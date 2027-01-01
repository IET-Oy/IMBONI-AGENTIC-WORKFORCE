"use client";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { useSave, type FormValues } from "@ui/use-save";
import { api, unwrap, type SaveSchedule, type ScheduleDetail } from "@/lib/api/client";
import { workspaceKey } from "@/lib/api/queries";
import { WEEKDAYS } from "@/lib/labels";
import { useAgentOptions, useDepartmentOptions, usePeopleOptions } from "@/lib/options";

const options = (pairs: readonly (readonly [string, string])[]) => pairs.map(([value, label]) => ({ value, label }));
const DOES = options([["task", "Make a task"], ["report", "Make a company report"], ["agent_check", "Check the AI employees"]]);
const EVERY = options([["hour", "Every hour"], ["day", "Every day"], ["week", "On days of the week"], ["month", "Every month"], ["quarter", "Every quarter"], ["days", "Every few days"], ["event", "When something happens"]]);
const EVENTS = options([["task.created", "A task is created"], ["task.completed", "A task is done"], ["task.overdue", "A task is overdue"], ["document.ready", "A document can be read"], ["approval.decided", "An approval is decided"]]);
const PERIODS = options([["day", "The last day"], ["week", "The last week"], ["month", "The last month"], ["quarter", "The last quarter"]]);
const PRIORITIES = options([["low", "Low"], ["normal", "Normal"], ["high", "High"], ["urgent", "Urgent"]]);
type Time = Extract<SaveSchedule["trigger"], { kind: "time" }>;
type Task = Extract<SaveSchedule["action"], { kind: "task" }>;

export function ScheduleDialog({ schedule, onSaved, onClose }: { schedule?: ScheduleDetail; onSaved?: (id: string) => void; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const plan = schedule?.plan ?? undefined;
  const time = plan?.trigger.kind === "time" ? plan.trigger : undefined;
  const task = plan?.action.kind === "task" ? plan.action : undefined;
  const [does, setDoes] = useState<string>(plan?.action.kind ?? "task");
  const [every, setEvery] = useState<string>(time?.every ?? (plan ? "event" : "week"));
  const people = usePeopleOptions();
  const agents = useAgentOptions({ activeOnly: true });
  const departments = useDepartmentOptions();
  const byEvent = does === "task" && every === "event";
  const choices = does === "task" ? EVERY : EVERY.filter((o) => o.value !== "event");
  const save = useSave({
    save: ({ values, form }: { values: FormValues; form: FormData }) => {
      const who = values.text("who");
      const trigger: SaveSchedule["trigger"] = byEvent ? { kind: "event", event: values.text("event") as never } : {
        kind: "time", every: every as Time["every"], at: every === "hour" ? `00:${values.text("minute").padStart(2, "0")}` : values.text("at"),
        weekdays: form.getAll("weekdays").map(Number), day_of_month: values.number("day_of_month") || 1, every_days: values.number("every_days") || 2,
        starts_on: values.id("starts_on"), day_off: values.text("day_off") as Time["day_off"],
      };
      const action: SaveSchedule["action"] = does === "task" ? {
        kind: "task", title: values.text("title"), description: values.text("description"), priority: values.text("priority") as Task["priority"], department_id: values.id("department_id"),
        assignee_member_id: who.startsWith("m:") ? who.slice(2) : null, assignee_agent_id: who.startsWith("a:") ? who.slice(2) : null, due_in_days: values.text("due_in_days") === "" ? null : values.number("due_in_days"),
      } : does === "report" ? { kind: "report", period: values.text("period") as "week" } : { kind: "agent_check" };
      const body: SaveSchedule = { name: values.text("name"), trigger, action, tell: form.getAll("tell").map(String), if_missed: values.checked("catch_up") ? "run" : "skip", max_retries: values.number("max_retries") };
      return schedule
        ? unwrap(api.PUT("/v1/workspaces/{workspace_id}/schedules/{schedule_id}", { params: { path: { workspace_id: workspace.id, schedule_id: schedule.id } }, body }))
        : unwrap(api.POST("/v1/workspaces/{workspace_id}/schedules", { params: { path: { workspace_id: workspace.id } }, body }));
    },
    message: schedule ? "Saved as a new version" : "Schedule created", refresh: workspaceKey(workspace.id), onDone: (saved) => { onClose(); onSaved?.(saved.id); },
  });
  const who = task?.assignee_agent_id ? `a:${task.assignee_agent_id}` : task?.assignee_member_id ? `m:${task.assignee_member_id}` : "";
  return (
    <FormDialog title={schedule ? "Change the schedule" : "New schedule"} submit={schedule ? "Save schedule" : "Create schedule"} saving={save} onSubmit={(values, form) => save.mutate({ values, form })} onClose={onClose}>
      <TextField label="Name" name="name" defaultValue={plan?.name} minLength={2} maxLength={120} required />
      <SelectField label="What should happen?" options={DOES} value={does} onChange={(e) => { setDoes(e.target.value); if (e.target.value !== "task" && every === "event") setEvery("week"); }} />
      {does === "task" && (
        <>
          <TextField label="Title of the task" name="title" defaultValue={task?.title} minLength={2} maxLength={200} required />
          <TextArea label="Description" name="description" defaultValue={task?.description} maxLength={4000} />
          <SelectField
            key={`who${agents.length}-${people.options.length}`} label="For whom?" name="who" defaultValue={who} placeholder="Choose" required hint="An AI employee starts at once. A person is told."
            options={[...agents.map((a) => ({ value: `a:${a.value}`, label: `AI: ${a.label}` })), ...people.options.map((p) => ({ value: `m:${p.value}`, label: p.label }))]}
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField label="Priority" name="priority" options={PRIORITIES} defaultValue={task?.priority ?? "normal"} />
            <TextField label="Days to do it (optional)" name="due_in_days" type="number" min={0} max={365} defaultValue={task?.due_in_days ?? ""} />
          </div>
          <SelectField key={departments.length} label="Department" name="department_id" placeholder="Whole company" options={departments} defaultValue={task?.department_id ?? ""} />
        </>
      )}
      {does === "report" && <SelectField label="About" name="period" options={PERIODS} defaultValue={plan?.action.kind === "report" ? plan.action.period : "week"} hint="Counted from your records. No AI writes it." />}
      {does === "agent_check" && <p className="text-sm">Lists AI employees that failed, wait for someone or can&apos;t work. Counted from your records, without AI.</p>}
      <SelectField label="When?" options={choices} value={every} onChange={(e) => setEvery(e.target.value)} />
      {byEvent && <SelectField label="What has to happen?" name="event" options={EVENTS} defaultValue={plan?.trigger.kind === "event" ? plan.trigger.event : undefined} hint="Tasks that schedules make don't count, so it can't go round in circles." />}
      {!byEvent && (
        <>
          {every === "week" && (
            <fieldset>
              <legend className="mb-1.5 text-sm font-medium">Days</legend>
              <div className="flex flex-wrap gap-2">
                {WEEKDAYS.map((day, index) => (
                  <label key={day} className="border-control has-checked:border-brand has-checked:bg-brand-soft has-checked:text-brand has-focus-visible:outline-brand flex min-h-11 min-w-14 items-center justify-center rounded-lg border px-3 text-sm font-medium has-focus-visible:outline-2 has-focus-visible:outline-offset-2">
                    <input type="checkbox" name="weekdays" value={index + 1} defaultChecked={time ? time.weekdays?.includes(index + 1) : index === 0} className="sr-only" />{day}
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            {every === "hour" ? <TextField label="Minutes past the hour" name="minute" type="number" min={0} max={59} defaultValue={Number(time?.at.slice(3) ?? 0)} required />
              : <TextField label="Time" name="at" type="time" defaultValue={time?.at ?? "09:00"} required />}
            {(every === "month" || every === "quarter") && <TextField label={every === "month" ? "Day of the month" : "Day of its first month"} name="day_of_month" type="number" min={1} max={28} defaultValue={time?.day_of_month ?? 1} required />}
            {every === "days" && <TextField label="Days between" name="every_days" type="number" min={2} max={365} defaultValue={time?.every_days ?? 2} required />}
            {every === "days" && <TextField label="Counted from" name="starts_on" type="date" defaultValue={time?.starts_on ?? ""} required />}
            <SelectField
              key={every} label="On a day off" name="day_off" defaultValue={time?.every === every ? time.day_off : every === "month" || every === "quarter" ? "next" : "skip"}
              options={options([["skip", "Leave it out"], ["run", "Do it all the same"], ...(every === "hour" ? [] : [["next", "Next working day"] as const])])}
            />
          </div>
          <Checkbox label="Make up for it if the time was missed" name="catch_up" defaultChecked={plan ? plan.if_missed === "run" : true} hint="Once, if Imboni stood still at that time" />
        </>
      )}
      <TextField label="Tries after a failure" name="max_retries" type="number" min={0} max={5} defaultValue={plan?.max_retries ?? 3} required hint="With a longer wait each time. Nothing is done twice." />
      {does !== "task" && (
        <fieldset className="max-h-60 overflow-y-auto">
          <legend className="text-sm font-medium">Who hears about it?</legend>
          <p className="text-muted text-sm">Nobody chosen: you.</p>
          {people.options.map((p) => <Checkbox key={p.value} label={p.label} name="tell" value={p.value} defaultChecked={plan?.tell?.includes(p.value)} />)}
        </fieldset>
      )}
      <p className="text-muted text-sm italic">It works with the rights of the person who saved it last. If they lose them, it stops.</p>
    </FormDialog>
  );
}
