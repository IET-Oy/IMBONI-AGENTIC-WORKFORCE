"use client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { useSave, type FormValues } from "@ui/use-save";
import { api, unwrap, type InformationSettings, type Requirement } from "@/lib/api/client";
import { registersQuery, workspaceKey } from "@/lib/api/queries";
import { FREQUENCIES, KINDS, toRequirement, USES } from "@/lib/information";
import { useAgentOptions, useDepartmentOptions, usePeopleOptions } from "@/lib/options";
import type { RecordField } from "@/lib/records";

type Chase = Pick<InformationSettings, "due_days" | "remind_every_days" | "escalate_after_days" | "escalate_to">;
const choices = (names: Record<string, string>) => Object.entries(names).map(([value, label]) => ({ value, label }));

/** When people are reminded, and who hears about it if nothing comes. */
export function ChaseFields({ chase }: { chase?: Chase }) {
  const first = (value: number | null | undefined, usual: number) => (chase ? (value ?? "") : usual);
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <TextField label="Days until it is due" name="due_days" type="number" min={1} max={90} defaultValue={first(chase?.due_days, 3)} required />
      <TextField label="Days between reminders" name="remind_every_days" type="number" min={1} max={30} defaultValue={first(chase?.remind_every_days, 1)} hint="Empty: no reminders." />
      <TextField label="Days overdue until it is passed on" name="escalate_after_days" type="number" min={1} max={90} defaultValue={first(chase?.escalate_after_days, 2)} hint="Empty: it is never passed on." />
      <SelectField label="Passed on to" name="escalate_to" defaultValue={chase?.escalate_to ?? "supervisor"} options={[{ value: "supervisor", label: "The supervisor, then the CEO" }, { value: "ceo", label: "The CEO" }]} />
    </div>
  );
}

/** A choice from the field's own options where it has them. */
function ValueField({ field, name, value }: { field?: RecordField; name: string; value: string | null | undefined }) {
  if (!field) return null;
  return field.kind === "choice"
    ? <SelectField key={field.key} label="Its value" name={name} defaultValue={value ?? ""} placeholder="Choose" required options={(field.options ?? []).map((option) => ({ value: option, label: option }))} />
    : <TextField key={field.key} label="Its value" name={name} defaultValue={value ?? ""} maxLength={200} required />;
}

export function RequirementDialog({ need, onClose }: { need?: Requirement; onClose: () => void }) {
  const { workspace, can } = useWorkspace();
  const departments = useDepartmentOptions(need && { id: need.department_id, name: need.department_name });
  const agents = useAgentOptions({ current: need?.agent_id ? [{ id: need.agent_id, name: need.agent_name ?? "Current AI employee" }] : [] });
  const people = usePeopleOptions({ id: need?.responsible_member_id ?? null, name: need?.responsible_name ?? null });
  const registers = useQuery({ ...registersQuery(workspace.id), enabled: can("records.read") });
  const [kind, setKind] = useState<Requirement["kind"]>(need?.kind ?? "record");
  const [use, setUse] = useState<keyof typeof USES>(need?.register_use ?? "file");
  const [register, setRegister] = useState(need?.register_id ?? "");
  const [frequency, setFrequency] = useState<Requirement["frequency"]>(need && need.frequency !== "event" ? need.frequency : "monthly");
  const [only, setOnly] = useState(need?.only_field ?? "");
  const [update, setUpdate] = useState(need?.update_field ?? "");
  const record = kind === "record";
  const listed = record || (kind === "period" && use !== "file");
  const fields: RecordField[] = registers.data?.find((r) => r.id === register)?.fields ?? [];
  const named = (kinds: string[]) => fields.filter((f) => kinds.includes(f.kind ?? "text")).map((f) => ({ value: f.key, label: f.name }));
  const save = useSave({
    save: (values: FormValues) => {
      const body = toRequirement(values, { kind, register, frequency, only, update }, fields.map((f) => f.key));
      const path = { workspace_id: workspace.id };
      return unwrap(need
        ? api.PUT("/v1/workspaces/{workspace_id}/requirements/{requirement_id}", { params: { path: { ...path, requirement_id: need.id } }, body })
        : api.POST("/v1/workspaces/{workspace_id}/requirements", { params: { path }, body }));
    },
    message: "Requirement saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={need ? "Change what is needed" : "New requirement"} submit="Save requirement" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <Checkbox label="Ask for it" name="enabled" defaultChecked={need?.enabled ?? true} />
      <TextField label="What is needed" name="title" defaultValue={need?.title} minLength={2} maxLength={120} required />
      <TextArea label="Why" name="reason" rows={2} maxLength={1000} defaultValue={need?.reason} hint="The person who is asked reads this." />
      <SelectField label="Department" name="department_id" placeholder="Choose" required options={departments} defaultValue={need?.department_id ?? ""} key={`d${departments.length}`} />
      <SelectField label="Kind" value={kind} onChange={(e) => setKind(e.target.value as Requirement["kind"])} options={choices(KINDS)} />
      {kind === "period" && <SelectField label="What is asked for" name="use" value={use} onChange={(e) => setUse(e.target.value as keyof typeof USES)} options={choices(USES)} />}
      {listed && <SelectField label="List" placeholder="Choose" required value={register} onChange={(e) => { setRegister(e.target.value); setOnly(""); setUpdate(""); }} options={(registers.data ?? []).map((r) => ({ value: r.id, label: `${r.name} (${r.department_name})` }))} />}
      {!record && (
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField label={kind === "standing" ? "Renewed" : "How often"} value={frequency} onChange={(e) => setFrequency(e.target.value as Requirement["frequency"])} options={choices(FREQUENCIES).filter((f) => f.value !== "event")} />
          {frequency === "custom" && <TextField label="Number of days" name="every_days" type="number" min={1} max={1000} defaultValue={need?.every_days ?? 30} required />}
        </div>
      )}
      {record && fields.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField label="Only for entries where" placeholder="Every entry" value={only} onChange={(e) => setOnly(e.target.value)} options={named(["choice", "text"])} />
          <ValueField field={fields.find((f) => f.key === only)} name="only_value" value={only === need?.only_field ? need?.only_value : ""} />
        </div>
      )}
      <SelectField label="Who asks" name="agent_id" placeholder="The AI employee that leads the department" options={agents} defaultValue={need?.agent_id ?? ""} key={`a${agents.length}`} />
      <SelectField label="Who gives it" name="responsible_member_id" placeholder="The department's manager" options={people.options} defaultValue={need?.responsible_member_id ?? ""} key={`p${people.options.length}`} hint="Without a manager, the person the daily reports are for." />
      <ChaseFields chase={need} />
      <fieldset>
        <legend className="font-medium">Before it counts as verified</legend>
        {record && fields.map((field) => <Checkbox key={field.key} label={`${field.name} stands in the file, as in the entry`} name={`match.${field.key}`} defaultChecked={need?.register_id === register && need?.rules?.matches?.includes(field.key)} />)}
        <Checkbox label="A person confirms it" name="person" defaultChecked={need?.rules?.person} hint="Even if the AI employee finds nothing wrong." />
        <TextArea label="Words that have to stand in it, one per line" name="words" rows={2} defaultValue={need?.rules?.words?.join("\n")} />
      </fieldset>
      {record && fields.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField label="Then change in the entry" placeholder="Nothing" value={update} onChange={(e) => setUpdate(e.target.value)} options={named(["choice", "text"])} hint="The AI employee does it if it may. Or else a person confirms it." />
          <ValueField field={fields.find((f) => f.key === update)} name="update_value" value={update === need?.update_field ? need?.update_value : ""} />
        </div>
      )}
    </FormDialog>
  );
}
