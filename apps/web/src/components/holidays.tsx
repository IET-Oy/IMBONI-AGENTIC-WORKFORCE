"use client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Card, Notice } from "@ui/feedback";
import { Checkbox, SelectField, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { regionOptions } from "@ui/regions";
import { formatDate } from "@ui/time";
import { useSave } from "@ui/use-save";
import { api, unwrap } from "@/lib/api/client";
import { holidaysQuery, publicHolidaysQuery, workspaceKey } from "@/lib/api/queries";

type Day = { day: string; name: string };
const named = (day: string) => formatDate(`${day}T12:00:00Z`, "UTC");

/** Days on which the company doesn't work, besides its usual free days. */
export function Holidays() {
  const { workspace, can, open } = useWorkspace();
  const editable = can("workspace.update") && open;
  const holidays = useQuery(holidaysQuery(workspace.id));
  const [adding, setAdding] = useState<"one" | "public">();
  const remove = useSave({
    save: (day: string) => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/holidays/{day}", { params: { path: { workspace_id: workspace.id, day } } })),
    message: "Day off removed", refresh: workspaceKey(workspace.id),
  });
  return (
    <Card className="p-5">
      <h2 className="text-lg font-semibold">Holidays and other days off</h2>
      <p className="text-muted mt-1 text-sm">Daily reports and due dates skip these days. A schedule can skip them or move on to <em>the next working day</em>.</p>
      {remove.error && <div className="mt-3"><Notice tone="error">{remove.error.message}</Notice></div>}
      <QueryState query={holidays}>
        {(days) => days.length === 0 ? <p className="mt-4 text-sm">None yet.</p> : (
          <ul className="divide-line mt-3 max-h-80 divide-y overflow-y-auto text-sm" tabIndex={0} aria-label="Days off">
            {days.map(({ day, name }) => (
              <li key={day} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
                <span className="min-w-0 wrap-break-word"><strong className="font-semibold">{named(day)}</strong> {name}</span>
                {editable && <Button variant="quiet" aria-label={`Remove ${name}, ${named(day)}`} busy={remove.isPending && remove.variables === day} onClick={() => remove.mutate(day)}>Remove</Button>}
              </li>
            ))}
          </ul>
        )}
      </QueryState>
      {editable && (
        <div className="mt-4 flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => setAdding("public")}>Choose public holidays</Button>
          <Button variant="secondary" onClick={() => setAdding("one")}>Add a day</Button>
        </div>
      )}
      {adding && <AddDays own={adding === "one"} onClose={() => setAdding(undefined)} />}
    </Card>
  );
}

function AddDays({ own, onClose }: { own: boolean; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const year = Number(new Intl.DateTimeFormat("en", { year: "numeric", timeZone: workspace.timezone }).format(new Date(workspace.as_of)));
  const [{ countries }] = useState(regionOptions);
  const [of, setOf] = useState({ country: workspace.country, year });
  const offered = useQuery({ ...publicHolidaysQuery(workspace.id, of), enabled: !own });
  const save = useSave({
    save: (days: Day[]) => unwrap(api.POST("/v1/workspaces/{workspace_id}/holidays", { params: { path: { workspace_id: workspace.id } }, body: { days } })),
    message: own ? "Day off added" : "Days off added", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  const some = own || !!offered.data?.days.length;
  return (
    <FormDialog
      title={own ? "Add a day off" : "Choose public holidays"} submit={some ? "Add" : undefined} saving={save} onClose={onClose}
      onSubmit={(values, form) => save.mutate(own ? [{ day: values.text("day"), name: values.text("name") }] : (offered.data?.days ?? []).filter((d) => form.getAll("days").includes(d.day)))}
    >
      {own ? (
        <>
          <TextField label="Day" name="day" type="date" required />
          <TextField label="Name" name="name" minLength={2} maxLength={80} required />
        </>
      ) : <p className="text-sm">From a public list. Check it against the official calendar: dates can change, and regions can have their own.</p>}
      {!own && (
        <QueryState query={offered}>
          {({ known, days }) => !known ? <Notice>There is no list for this country and year. Add the days by hand.</Notice> : days.length === 0 ? <p className="text-sm">All of them are days off already.</p> : (
            <fieldset key={`${of.country}${of.year}`} className="max-h-72 overflow-y-auto">
              <legend className="text-sm font-medium">Days your company is closed</legend>
              {days.map((d) => <Checkbox key={d.day} label={`${d.name}, ${named(d.day)}`} name="days" value={d.day} defaultChecked />)}
            </fieldset>
          )}
        </QueryState>
      )}
      {!own && (
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField label="Country" options={countries} value={of.country} onChange={(e) => setOf({ ...of, country: e.target.value })} />
          <SelectField label="Year" options={[year, year + 1].map((n) => ({ value: String(n), label: String(n) }))} value={String(of.year)} onChange={(e) => setOf({ ...of, year: Number(e.target.value) })} />
        </div>
      )}
    </FormDialog>
  );
}
