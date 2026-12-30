"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useRef, type ReactNode } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Notice } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import type { Graph, GraphNode, Problem } from "@/lib/api/client";
import { ACTION_TYPE_OPTIONS } from "@/lib/governance";
import { connectionsQuery } from "@/lib/api/queries";
import { WEEKDAYS, words } from "@/lib/labels";
import { useAgentOptions, useDepartmentOptions, usePeopleOptions, useProjectOptions } from "@/lib/options";
import { canConnect, connect, EVENTS, KINDS, PORT_NAMES, portsOf, valuesFor } from "@/lib/workflow";

const pick = (values: readonly string[]) => values.map((value) => ({ value, label: words(value) }));
const OPERATORS = ["equals", "not_equals", "contains", "not_contains", "greater_than", "less_than", "is_empty", "is_not_empty"];
const OPERATIONS: Record<string, { label: string; argument?: string }> = {
  text: { label: "Write a text" }, uppercase: { label: "Make uppercase" }, lowercase: { label: "Make lowercase" },
  shorten: { label: "Shorten", argument: "Number of characters" }, add: { label: "Add", argument: "Number to add" },
  subtract: { label: "Subtract", argument: "Number to subtract" }, multiply: { label: "Multiply", argument: "Multiply by" },
  divide: { label: "Divide", argument: "Divide by" }, round: { label: "Round", argument: "Decimals" }, add_days: { label: "Add days to a date", argument: "Days" },
};
/** A short name for use in texts, made from what the person typed. */
export const toKey = (text: string) => text.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "_").replace(/^[^a-z]+/, "").slice(0, 40);

type Values = { value: string; label: string }[];

/** A text that can contain values of earlier steps. */
function Template({ label, value, onChange, values, long, max, hint }: {
  label: string; value: string; onChange: (value: string) => void; values: Values; long?: boolean; max: number; hint?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const insert = (reference: string) => {
    const field = box.current?.querySelector<HTMLInputElement | HTMLTextAreaElement>("input, textarea");
    const [from, to] = [field?.selectionStart ?? value.length, field?.selectionEnd ?? value.length];
    onChange(`${value.slice(0, from)}${reference}${value.slice(to)}`.slice(0, max));
  };
  const props = { label, value, maxLength: max, hint, onChange: (e: { target: { value: string } }) => onChange(e.target.value) };
  return (
    <div ref={box} className="space-y-2">
      {long ? <TextArea {...props} /> : <TextField {...props} />}
      <select aria-label={`Insert a value into ${label}`} value="" onChange={(e) => e.target.value && insert(e.target.value)} className="border-control glass-control text-muted min-h-11 w-full rounded-lg border px-3 text-sm">
        <option value="">Insert a value…</option>
        {values.map((v) => <option key={v.value} value={v.value}>{v.label}</option>)}
      </select>
    </div>
  );
}

function Rows<T>({ name, rows, onChange, empty, most, children }: {
  name: string; rows: T[]; onChange: (rows: T[]) => void; empty: () => T; most: number; children: (row: T, set: (changes: Partial<T>) => void, index: number) => ReactNode;
}) {
  return (
    <div className="space-y-3">
      {rows.map((row, index) => (
        <fieldset key={index} className="border-line space-y-3 rounded-lg border p-3">
          <legend className="sr-only">{`${name} ${index + 1}`}</legend>
          {children(row, (changes) => onChange(rows.map((r, i) => (i === index ? { ...r, ...changes } : r))), index)}
          <Button variant="quiet" className="-ml-3 px-3!" aria-label={`Remove ${name.toLowerCase()} ${index + 1}`} onClick={() => onChange(rows.filter((_, i) => i !== index))}><Trash2 aria-hidden className="size-4" /> Remove</Button>
        </fieldset>
      ))}
      {rows.length < most && <Button variant="secondary" onClick={() => onChange([...rows, empty()])}><Plus aria-hidden className="size-4" /> Add {name.toLowerCase()}</Button>}
    </div>
  );
}

export function StepForm({ graph, node, problems, onChange, onRemove }: {
  graph: Graph; node: GraphNode; problems: Problem[]; onChange: (graph: Graph) => void; onRemove: () => void;
}) {
  const set = (changes: object) => onChange({ ...graph, nodes: graph.nodes.map((n) => (n.id === node.id ? ({ ...n, ...changes } as GraphNode) : n)) });
  return (
    <div className="space-y-5">
      <div>
        <p className="text-muted text-sm">{KINDS[node.type].label}. {KINDS[node.type].help}.</p>
      </div>
      {problems.length > 0 && <Notice tone="warn"><ul className="space-y-1">{problems.map((p) => <li key={p.message}>{p.message}</li>)}</ul></Notice>}
      <TextField label="Step name" value={node.name} maxLength={120} required onChange={(e) => set({ name: e.target.value })} />
      <Settings node={node} set={set} values={valuesFor(graph, node.id, node.type === "transform")} />
      <Onward graph={graph} node={node} onChange={onChange} />
      <Button variant="danger" onClick={onRemove}><Trash2 aria-hidden className="size-4" /> Remove step</Button>
    </div>
  );
}

/** The lines out of a step, for people who can't or don't want to draw them. */
function Onward({ graph, node, onChange }: { graph: Graph; node: GraphNode; onChange: (graph: Graph) => void }) {
  const name = (id: string) => graph.nodes.find((n) => n.id === id)?.name ?? id;
  return portsOf(node.type).map((port) => {
    const lines = graph.edges.filter((e) => e.source === node.id && e.port === port);
    const others = graph.nodes.filter((n) => canConnect(graph, node.id, n.id) && !lines.some((e) => e.target === n.id));
    return (
      <div key={port} className="space-y-2">
        <SelectField
          label={port === "next" ? "Goes on to" : `${PORT_NAMES[port]} goes on to`} placeholder={lines.length ? "Add another step at the same time" : "Choose a step"}
          options={others.map((n) => ({ value: n.id, label: n.name }))} value=""
          onChange={(e) => e.target.value && onChange(connect(graph, { source: node.id, port, target: e.target.value }))}
        />
        <ul className="space-y-1 text-sm">
          {lines.map((edge) => (
            <li key={edge.target} className="bg-sunken flex items-center justify-between gap-2 rounded-lg pl-3">
              <span className="min-w-0 wrap-break-word">{name(edge.target)}</span>
              <Button variant="quiet" aria-label={`Disconnect ${name(edge.target)}`} onClick={() => onChange({ ...graph, edges: graph.edges.filter((e) => e !== edge) })}>Disconnect</Button>
            </li>
          ))}
        </ul>
      </div>
    );
  });
}

const Days = ({ value, set }: { value: number | null | undefined; set: (changes: object) => void }) => (
  <TextField label="Due after (days, optional)" type="number" min={0} max={365} value={value ?? ""} onChange={(e) => set({ due_in_days: e.target.value === "" ? null : Number(e.target.value) })} />
);

function Settings({ node, set, values }: { node: GraphNode; set: (changes: object) => void; values: Values }) {
  const { workspace } = useWorkspace();
  const agents = useAgentOptions({ activeOnly: true });
  const people = usePeopleOptions();
  const departments = useDepartmentOptions();
  const projects = useProjectOptions();
  const connections = useQuery(connectionsQuery(workspace.id));
  const choose = (key: string) => (e: { target: { value: string } }) => set({ [key]: e.target.value || null });
  switch (node.type) {
    case "start":
      return (
        <div className="space-y-3">
          <p className="text-sm font-medium">What the person fills in</p>
          <Rows name="Field" rows={node.fields} most={10} onChange={(fields) => set({ fields })} empty={() => ({ key: `field_${node.fields.length + 1}`, label: `Field ${node.fields.length + 1}`, required: true })}>
            {(field, change) => (
              <>
                <TextField label="Label" value={field.label} maxLength={100} required onChange={(e) => change({ label: e.target.value })} />
                <TextField label="Short name" value={field.key} maxLength={40} hint="Used to insert the value. Changing it breaks texts that use it." onChange={(e) => change({ key: toKey(e.target.value) || field.key })} />
                <Checkbox label="Has to be filled in" checked={field.required} onChange={(e) => change({ required: e.target.checked })} />
              </>
            )}
          </Rows>
        </div>
      );
    case "schedule":
      return (
        <>
          <SelectField label="How often" options={[["hour", "Every hour"], ["day", "Every day"], ["week", "Every week"], ["month", "Every month"]].map(([value, label]) => ({ value: value!, label: label! }))} value={node.every} onChange={(e) => set({ every: e.target.value })} />
          <TextField label={node.every === "hour" ? "Minutes past the hour" : "Time"} type="time" value={node.at} required onChange={(e) => e.target.value && set({ at: e.target.value })} hint={`${node.every === "hour" ? "Only the minutes count. " : ""}Company time: ${workspace.timezone}`} />
          {node.every === "week" && (
            <fieldset>
              <legend className="mb-1.5 text-sm font-medium">Days</legend>
              <div className="flex flex-wrap gap-x-4">
                {WEEKDAYS.map((day, i) => <Checkbox key={day} label={day} checked={node.weekdays.includes(i + 1)} onChange={(e) => set({ weekdays: e.target.checked ? [...node.weekdays, i + 1].sort() : node.weekdays.filter((d) => d !== i + 1) })} />)}
              </div>
            </fieldset>
          )}
          {node.every === "month" && <TextField label="Day of the month" type="number" min={1} max={28} value={node.day_of_month} onChange={(e) => set({ day_of_month: Math.min(28, Math.max(1, Number(e.target.value))) })} />}
          <Checkbox label="Only on working days" checked={node.working_days_only} onChange={(e) => set({ working_days_only: e.target.checked })} hint="As set under Settings" />
        </>
      );
    case "event":
      return <SelectField label="When" placeholder="Choose the event" options={EVENTS} value={node.event ?? ""} onChange={choose("event")} hint="It reacts to what happens after you activate it" />;
    case "condition":
      return (
        <>
          <SelectField label="Yes, if" options={[{ value: "all", label: "Every rule holds" }, { value: "any", label: "At least one rule holds" }]} value={node.match} onChange={(e) => set({ match: e.target.value })} />
          <Rows name="Rule" rows={node.rules} most={10} onChange={(rules) => set({ rules })} empty={() => ({ value: "", operator: "equals" as const, compare: "" })}>
            {(rule, change, i) => (
              <>
                <Template label={`Value ${i + 1}`} value={rule.value} max={500} values={values} onChange={(value) => change({ value })} />
                <SelectField label="Comparison" options={pick(OPERATORS)} value={rule.operator} onChange={(e) => change({ operator: e.target.value as typeof rule.operator })} />
                {!rule.operator.startsWith("is_") && <Template label={`Compare ${i + 1} with`} value={rule.compare} max={500} values={values} onChange={(compare) => change({ compare })} />}
              </>
            )}
          </Rows>
        </>
      );
    case "ai_agent":
      return (
        <>
          <SelectField label="AI employee" placeholder="Choose an AI employee" options={agents} value={node.agent_id ?? ""} onChange={choose("agent_id")} hint="It uses its own current profile, model and limits, and asks for approval as usual" />
          <Template label="What to do" long value={node.instruction} max={5000} values={values} onChange={(instruction) => set({ instruction })} />
          <Days value={node.due_in_days} set={set} />
        </>
      );
    case "delegate":
      return (
        <>
          <SelectField label="Passed on by" placeholder="Choose an AI employee" options={agents} value={node.from_agent_id ?? ""} onChange={choose("from_agent_id")} />
          <SelectField label="Done by" placeholder="Choose an AI employee" options={agents} value={node.agent_id ?? ""} onChange={choose("agent_id")} hint="The two have to be colleagues in their profiles. The stricter limits of both apply." />
          <Template label="What to do" long value={node.instruction} max={5000} values={values} onChange={(instruction) => set({ instruction })} />
          <Template label="What a good result is" value={node.deliverable} max={1000} values={values} onChange={(deliverable) => set({ deliverable })} />
          <Days value={node.due_in_days} set={set} />
        </>
      );
    case "task":
      return (
        <>
          <Template label="Task title" value={node.title} max={200} values={values} onChange={(title) => set({ title })} />
          <Template label="Description" long value={node.description} max={5000} values={values} onChange={(description) => set({ description })} />
          <SelectField
            label="Assign to" placeholder="Nobody yet"
            options={[...people.options.map((o) => ({ ...o, value: `member:${o.value}` })), ...agents.map((o) => ({ value: `agent:${o.value}`, label: `AI: ${o.label}` }))]}
            value={node.assignee_member_id ? `member:${node.assignee_member_id}` : node.assignee_agent_id ? `agent:${node.assignee_agent_id}` : ""}
            onChange={(e) => {
              const [kind, id = null] = e.target.value.split(":");
              set({ assignee_member_id: kind === "member" ? id : null, assignee_agent_id: kind === "agent" ? id : null });
            }}
          />
          <SelectField label="Department" placeholder="Whole company" options={departments} value={node.department_id ?? ""} onChange={choose("department_id")} />
          <SelectField label="Project" placeholder="No project" options={projects} value={node.project_id ?? ""} onChange={choose("project_id")} />
          <SelectField label="Priority" options={pick(["low", "normal", "high", "urgent"])} value={node.priority} onChange={(e) => set({ priority: e.target.value })} />
          <Days value={node.due_in_days} set={set} />
          <Checkbox label="Wait until the task has ended" checked={node.wait} onChange={(e) => set({ wait: e.target.checked })} />
          <Checkbox label="Someone has to approve the result" checked={node.requires_approval} onChange={(e) => set({ requires_approval: e.target.checked })} />
        </>
      );
    case "integration":
      return (
        <>
          <SelectField label="Connection" placeholder="Choose a connection" options={(connections.data ?? []).filter((c) => c.enabled).map((c) => ({ value: c.id, label: `${c.name} (${c.host})` }))} value={node.connection_id ?? ""} onChange={choose("connection_id")} hint="Added under Integrations, for example a webhook of n8n" />
          <Rows name="Value" rows={node.payload} most={30} onChange={(payload) => set({ payload })} empty={() => ({ key: `value_${node.payload.length + 1}`, value: "" })}>
            {(field, change, i) => (
              <>
                <TextField label="Name" value={field.key} maxLength={40} onChange={(e) => change({ key: toKey(e.target.value) || field.key })} />
                <Template label={`Content ${i + 1}`} value={field.value} max={5000} values={values} onChange={(value) => change({ value })} />
              </>
            )}
          </Rows>
        </>
      );
    case "transform":
      return (
        <Rows name="Value" rows={node.steps} most={20} onChange={(steps) => set({ steps })} empty={() => ({ key: `value_${node.steps.length + 1}`, operation: "text" as const, value: "", argument: "" })}>
          {(step, change, i) => (
            <>
              <TextField label="Name of the result" value={step.key} maxLength={40} onChange={(e) => change({ key: toKey(e.target.value) || step.key })} />
              <SelectField label="What to do" options={Object.entries(OPERATIONS).map(([value, { label }]) => ({ value, label }))} value={step.operation} onChange={(e) => change({ operation: e.target.value as typeof step.operation })} />
              <Template label={`Input ${i + 1}`} value={step.value} max={5000} values={values} onChange={(value) => change({ value })} />
              {OPERATIONS[step.operation]?.argument && <Template label={`${OPERATIONS[step.operation]!.argument} (${i + 1})`} value={step.argument} max={500} values={values} onChange={(argument) => change({ argument })} />}
            </>
          )}
        </Rows>
      );
    case "notification":
      return (
        <>
          <SelectField label="Who" options={[{ value: "requester", label: "The person the run works for" }, { value: "member", label: "A certain person" }, { value: "department_manager", label: "A department's manager" }]} value={node.to} onChange={(e) => set({ to: e.target.value })} />
          {node.to === "member" && <SelectField label="Person" placeholder="Choose a person" options={people.options} value={node.member_id ?? ""} onChange={choose("member_id")} />}
          {node.to === "department_manager" && <SelectField label="Department" placeholder="Choose a department" options={departments} value={node.department_id ?? ""} onChange={choose("department_id")} hint="The owners are told if it has no manager" />}
          <Template label="Message" value={node.message} max={280} values={values} onChange={(message) => set({ message })} hint="Shown under Notifications in Imboni. No email is sent." />
        </>
      );
    case "approval":
      return (
        <>
          <Template label="Question to decide" value={node.title} max={200} values={values} onChange={(title) => set({ title })} />
          <Template label="Details" long value={node.details} max={5000} values={values} onChange={(details) => set({ details })} />
          <SelectField label="Kind" options={ACTION_TYPE_OPTIONS} value={node.action_type} onChange={(e) => set({ action_type: e.target.value as typeof node.action_type })} hint="Your company's rules for this kind say who may decide" />
          <SelectField label="Department" placeholder="Whole company" options={departments} value={node.department_id ?? ""} onChange={choose("department_id")} hint="That department's manager can decide, as well as company-wide approvers" />
          <Checkbox label="Someone else has to decide" checked={node.someone_else} onChange={(e) => set({ someone_else: e.target.checked })} hint="Not the person the run works for" />
          <TextField label="Hours to wait (optional)" type="number" min={1} max={2160} value={node.wait_hours ?? ""} onChange={(e) => set({ wait_hours: e.target.value === "" ? null : Number(e.target.value) })} hint="No answer by then counts as not approved" />
        </>
      );
    case "delay":
      return (
        <div className="grid grid-cols-2 gap-4">
          <TextField label="Wait" type="number" min={1} max={1000} value={node.amount} onChange={(e) => set({ amount: Math.min(1000, Math.max(1, Number(e.target.value))) })} />
          <SelectField label="Unit" options={pick(["minutes", "hours", "days"])} value={node.unit} onChange={(e) => set({ unit: e.target.value })} />
        </div>
      );
    case "end":
      return (
        <>
          <SelectField label="The run counts as" options={[{ value: "success", label: "Finished" }, { value: "failure", label: "Failed" }]} value={node.outcome} onChange={(e) => set({ outcome: e.target.value })} />
          <Template label="Closing message" value={node.message} max={1000} values={values} onChange={(message) => set({ message })} />
        </>
      );
  }
}
