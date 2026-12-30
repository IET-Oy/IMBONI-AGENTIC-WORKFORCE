"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { DocumentChoices, Group, KpiFields, Lines, StatusBadge, useCatalogue } from "@/components/agent-fields";
import { BulletList, EditableCard, Fact, Facts, KpiList, ProgressLink } from "@/components/agent-page";
import { Portrait } from "@/components/portrait";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { useSave } from "@ui/use-save";
import { cleanLines } from "@/lib/agent-profile";
import { api, unwrap, type DepartmentDetail } from "@/lib/api/client";
import { agentsQuery, departmentQuery, workspaceKey } from "@/lib/api/queries";
import { words } from "@/lib/labels";
import { useDepartmentOptions, usePeopleOptions } from "@/lib/options";

const SECTIONS = { details: "Details", goals: "Objectives and KPIs", procedures: "Procedures", knowledge: "Knowledge", limits: "Limits for AI employees" };
type Section = keyof typeof SECTIONS;

export function DepartmentPage({ departmentId }: { departmentId: string }) {
  const { workspace } = useWorkspace();
  const department = useQuery(departmentQuery(workspace.id, departmentId));
  return (
    <>
      <Link href={`/w/${workspace.id}/departments`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All departments</Link>
      <QueryState query={department}>{(data) => <DepartmentView department={data} />}</QueryState>
    </>
  );
}

function DepartmentView({ department }: { department: DepartmentDetail }) {
  const { can, open } = useWorkspace();
  const catalogue = useCatalogue();
  const [editing, setEditing] = useState<Section>();
  const edit = (section: Section) => (can("departments.manage") && open ? () => setEditing(section) : undefined);
  return (
    <>
      <PageHeader title={department.name} description={department.description} action={department.status !== "active" && <Badge>{words(department.status)}</Badge>} />
      <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
        <div className="grid min-w-0 gap-4">
          <EditableCard title={SECTIONS.goals} onEdit={edit("goals")}>
            <Facts>
              <Fact label="Objectives">{BulletList({ items: department.objectives })}</Fact>
              <Fact label="KPIs">{department.kpis.length > 0 && <KpiList items={department.kpis} />}</Fact>
            </Facts>
            <ProgressLink query={`department=${department.id}`} />
          </EditableCard>
          <EditableCard title={SECTIONS.procedures} onEdit={edit("procedures")}>
            {department.procedures.length === 0 ? <p className="text-muted text-sm">No procedures yet.</p> : department.procedures.map((procedure, i) => (
              <details key={i} className="border-line border-t text-sm first-of-type:border-0">
                <summary className="min-h-11 py-3 font-medium wrap-break-word">{procedure.title}</summary>
                <p className="pb-3 wrap-break-word whitespace-pre-line">{procedure.body}</p>
              </details>
            ))}
          </EditableCard>
          <EditableCard title={SECTIONS.knowledge} onEdit={edit("knowledge")}>
            <Facts>
              <Fact label="Notes">{department.knowledge_notes}</Fact>
              <Fact label="Documents">{BulletList({ items: department.documents.map((d) => d.name) })}</Fact>
            </Facts>
          </EditableCard>
        </div>
        <div className="grid min-w-0 gap-4">
          <EditableCard title={SECTIONS.details} onEdit={edit("details")}>
            <Facts>
              <Fact label="Manager">{department.manager_name}</Fact>
              <Fact label="Part of">{department.parent_name}</Fact>
              <Fact label="People">{String(department.member_count)}</Fact>
              <Fact label="Open tasks">{String(department.open_task_count)}</Fact>
            </Facts>
          </EditableCard>
          {can("agents.read") && <Team department={department} />}
          <EditableCard title={SECTIONS.limits} onEdit={edit("limits")}>
            <Facts>
              <Fact label="Most independence allowed">{catalogue?.autonomy.find((a) => a.code === department.max_autonomy)?.name ?? words(department.max_autonomy)}</Fact>
              <Fact label="Blocked tools">{department.blocked_tools.length > 0 ? <BulletList items={department.blocked_tools.map((c) => catalogue?.tools.find((t) => t.code === c)?.name ?? c)} /> : "None"}</Fact>
            </Facts>
          </EditableCard>
        </div>
      </div>
      {editing && <DepartmentDialog department={department} section={editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}

function Team({ department }: { department: DepartmentDetail }) {
  const { workspace } = useWorkspace();
  const agents = useQuery(agentsQuery(workspace.id, { department_id: department.id, page_size: 100 }));
  return (
    <EditableCard title="AI employees">
      <QueryState query={agents}>
        {(data) => data.items.length === 0 ? <p className="text-muted text-sm">None yet.</p> : (
          <ul className="space-y-3 text-sm">
            {data.items.map((agent) => (
              <li key={agent.id} className="flex items-center gap-3">
                <Portrait id={agent.portrait_id} name={agent.display_name} />
                <div className="min-w-0 flex-1">
                  <Link href={`/w/${workspace.id}/agents/${agent.id}`} className="font-medium wrap-break-word underline-offset-4 hover:underline">{agent.display_name}</Link>
                  <p className="text-muted wrap-break-word">{agent.job_title}</p>
                </div>
                <StatusBadge status={agent.status} />
              </li>
            ))}
          </ul>
        )}
      </QueryState>
    </EditableCard>
  );
}

function DepartmentDialog({ department, section, onClose }: { department: DepartmentDetail; section: Section; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const [draft, setDraft] = useState(department);
  const set = (change: Partial<DepartmentDetail>) => setDraft((current) => ({ ...current, ...change }));
  const client = useQueryClient();
  const save = useSave({
    save: () => unwrap(api.PUT("/v1/workspaces/{workspace_id}/departments/{department_id}", {
      params: { path: { workspace_id: workspace.id, department_id: department.id } },
      body: {
        name: draft.name, description: draft.description, status: draft.status, parent_id: draft.parent_id, manager_member_id: draft.manager_member_id,
        document_ids: draft.document_ids, objectives: cleanLines(draft.objectives), kpis: draft.kpis, procedures: draft.procedures,
        knowledge_notes: draft.knowledge_notes, blocked_tools: draft.blocked_tools, max_autonomy: draft.max_autonomy,
        // From the draft, so a newer change arriving meanwhile is not overwritten.
        updated_at: draft.updated_at,
      },
    })),
    message: (saved) => `${saved.name} was saved`,
    refresh: workspaceKey(workspace.id),
    onDone: (saved) => { client.setQueryData(departmentQuery(workspace.id, saved.id).queryKey, saved); onClose(); },
  });
  const fields = { draft, set, department };
  return (
    <FormDialog title={`${SECTIONS[section]}: ${department.name}`} submit="Save changes" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      {section === "details" && <DetailFields {...fields} />}
      {section === "goals" && (
        <>
          <Lines label="Objectives" value={draft.objectives} onChange={(objectives) => set({ objectives })} />
          <KpiFields value={draft.kpis} onChange={(kpis) => set({ kpis })} />
        </>
      )}
      {section === "procedures" && <ProcedureFields {...fields} />}
      {section === "knowledge" && (
        <>
          <TextArea label="Notes" value={draft.knowledge_notes} onChange={(e) => set({ knowledge_notes: e.target.value })} maxLength={8000} hint="What everyone in this department should know." />
          <DocumentChoices value={draft.document_ids} onChange={(document_ids) => set({ document_ids })} current={department.documents} />
        </>
      )}
      {section === "limits" && <LimitFields {...fields} />}
    </FormDialog>
  );
}

type Fields = { draft: DepartmentDetail; set: (change: Partial<DepartmentDetail>) => void; department: DepartmentDetail };

function DetailFields({ draft, set, department }: Fields) {
  const people = usePeopleOptions({ id: department.manager_member_id ?? null, name: department.manager_name });
  const departments = useDepartmentOptions({ id: department.parent_id ?? null, name: department.parent_name }).filter((o) => o.value !== department.id);
  return (
    <>
      <TextField label="Name" value={draft.name} onChange={(e) => set({ name: e.target.value })} minLength={2} maxLength={80} required />
      <TextArea label="Description" value={draft.description} onChange={(e) => set({ description: e.target.value })} maxLength={500} />
      <SelectField
        label="Manager" placeholder="No manager yet" options={people.options} value={draft.manager_member_id ?? ""} onChange={(e) => set({ manager_member_id: e.target.value || null })}
        hint={`What they can do comes from their role, which you set under People.${people.truncated ? " Shows the first 100 people." : ""}`}
      />
      <SelectField label="Part of" placeholder="No other department" options={departments} value={draft.parent_id ?? ""} onChange={(e) => set({ parent_id: e.target.value || null })} />
      <SelectField
        label="Status" value={draft.status} onChange={(e) => set({ status: e.target.value as DepartmentDetail["status"] })}
        options={(["active", "inactive", "archived"] as const).map((value) => ({ value, label: words(value) }))}
        hint="Records stay when it's inactive or archived, but nothing new can be added to it. An archived department also leaves the list."
      />
    </>
  );
}

function ProcedureFields({ draft, set }: Fields) {
  const change = (index: number, part: Partial<DepartmentDetail["procedures"][number]>) =>
    set({ procedures: draft.procedures.map((p, i) => (i === index ? { ...p, ...part } : p)) });
  return (
    <Group legend="Standard procedures">
      <ul className="space-y-3">
        {draft.procedures.map((procedure, index) => (
          <li key={index} className="border-line space-y-3 rounded-lg border p-3">
            <TextField label={`Procedure ${index + 1}`} value={procedure.title} onChange={(e) => change(index, { title: e.target.value })} minLength={2} maxLength={120} required />
            <TextArea label="Steps" value={procedure.body} onChange={(e) => change(index, { body: e.target.value })} maxLength={5000} required />
            <Button variant="quiet" aria-label={`Remove procedure ${index + 1}`} onClick={() => set({ procedures: draft.procedures.filter((_, i) => i !== index) })}><Trash2 aria-hidden className="size-4" /> Remove</Button>
          </li>
        ))}
      </ul>
      {draft.procedures.length < 20 && <Button variant="secondary" className="mt-3" onClick={() => set({ procedures: [...draft.procedures, { title: "", body: "" }] })}><Plus aria-hidden className="size-4" /> Add a procedure</Button>}
    </Group>
  );
}

function LimitFields({ draft, set }: Fields) {
  const catalogue = useCatalogue();
  return (
    <>
      <SelectField
        label="Most independence allowed" value={draft.max_autonomy} options={(catalogue?.autonomy ?? []).map((a) => ({ value: a.code, label: a.name }))}
        onChange={(e) => set({ max_autonomy: e.target.value as DepartmentDetail["max_autonomy"] })} hint="Applies to every AI employee here, whatever its own profile says."
      />
      <Group legend="Blocked tools" hint="No AI employee in this department may use these.">
        {(catalogue?.tools ?? []).map((tool) => (
          <Checkbox
            key={tool.code} label={tool.name} hint={tool.description} checked={draft.blocked_tools.includes(tool.code)}
            onChange={(e) => set({ blocked_tools: e.target.checked ? [...draft.blocked_tools, tool.code] : draft.blocked_tools.filter((t) => t !== tool.code) })}
          />
        ))}
      </Group>
    </>
  );
}
