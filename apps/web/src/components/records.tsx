"use client";
import { useQuery } from "@tanstack/react-query";
import { Pencil, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type RecordItem, type Register } from "@/lib/api/client";
import { recordsQuery, registersQuery, workspaceKey } from "@/lib/api/queries";
import { useDepartmentOptions } from "@/lib/options";
import { KINDS, toDrafts, toFields, type FieldDraft, type RecordField } from "@/lib/records";

const PAGE_SIZE = 20;
const who = (register: Register) => (register.visibility === "company" ? "Whole company" : "Department only");
const records = (n: number) => (n === 1 ? "1 record" : `${n} records`);

function byDepartment(registers: Register[]) {
  const groups = new Map<string, Register[]>();
  for (const register of registers) groups.set(register.department_name, [...(groups.get(register.department_name) ?? []), register]);
  return [...groups];
}

function NoAccess() {
  return <Notice tone="warn">Your role can&apos;t see records.</Notice>;
}

export function Registers() {
  const { workspace, can, open } = useWorkspace();
  const [adding, setAdding] = useState(false);
  const allowed = can("records.read");
  const registers = useQuery({ ...registersQuery(workspace.id), enabled: allowed });
  const manage = can("records.manage") && open;
  const defaults = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/registers/defaults", { params: { path: { workspace_id: workspace.id } } })),
    message: ({ added }) => (added ? `${added} added` : "You already have all of them"), refresh: workspaceKey(workspace.id),
  });
  if (!allowed) return <NoAccess />;
  return (
    <>
      <PageHeader
        title="Records" description="What each department keeps track of. Its AI employee reads and fills these in too, within its rights."
        action={manage && (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" busy={defaults.isPending} onClick={() => defaults.mutate()}>Add missing defaults</Button>
            <Button onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" /> New list</Button>
          </div>
        )}
      />
      {defaults.error && <div className="mb-4"><Notice tone="error">{defaults.error.message}</Notice></div>}
      <QueryState query={registers}>
        {(data) => data.length === 0 ? <Card><EmptyState title="No lists that you may see">Department-only lists are shown to that department and to administrators.</EmptyState></Card> : (
          <div className="grid items-start gap-4 md:grid-cols-2 xl:grid-cols-3">
            {byDepartment(data).map(([department, lists]) => (
              <Card key={department} className="min-w-0 p-4 sm:p-5">
                <h2 className="font-semibold wrap-break-word">{department}</h2>
                <ul className="divide-line mt-2 divide-y text-sm">
                  {lists.map((register) => (
                    <li key={register.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-2">
                      <Link href={`/w/${workspace.id}/records/${register.id}`} className="min-w-0 py-1 font-medium wrap-break-word underline-offset-4 hover:underline">{register.name}</Link>
                      <span className="text-muted flex items-center gap-2">{records(register.records)}{register.visibility === "company" && <Badge>Whole company</Badge>}</span>
                    </li>
                  ))}
                </ul>
              </Card>
            ))}
          </div>
        )}
      </QueryState>
      {adding && <RegisterDialog onClose={() => setAdding(false)} />}
    </>
  );
}

export function RegisterPage({ registerId }: { registerId: string }) {
  const { workspace, can } = useWorkspace();
  const allowed = can("records.read");
  const registers = useQuery({ ...registersQuery(workspace.id), enabled: allowed });
  if (!allowed) return <NoAccess />;
  return (
    <>
      <Link href={`/w/${workspace.id}/records`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All records</Link>
      <QueryState query={registers}>
        {(data) => {
          const register = data.find((item) => item.id === registerId);
          return register ? <RegisterView register={register} /> : <Notice tone="warn">This list isn&apos;t here, or you may not see it.</Notice>;
        }}
      </QueryState>
    </>
  );
}

const shown = (field: RecordField, value: string | number) => (field.kind === "date" ? formatDay(String(value)) : field.kind === "number" ? Number(value).toLocaleString("en") : String(value));

function RegisterView({ register }: { register: Register }) {
  const { workspace, open } = useWorkspace();
  const url = useUrlState();
  const [dialog, setDialog] = useState<{ kind: "record" | "delete"; record?: RecordItem } | { kind: "list" | "delete-list" }>();
  const items = useQuery(recordsQuery(workspace.id, register.id, { q: url.get("q") || undefined, page: url.page, page_size: PAGE_SIZE }));
  const close = () => setDialog(undefined);
  const write = register.can_write && open;
  const manage = register.can_manage && open;
  return (
    <>
      <PageHeader
        title={register.name} description={[register.description, `${register.department_name}, ${who(register).toLowerCase()}.`].filter(Boolean).join(" ")}
        action={(write || manage) && (
          <div className="flex flex-wrap gap-2">
            {manage && <Button variant="secondary" onClick={() => setDialog({ kind: "list" })}>Change the list</Button>}
            {manage && register.records === 0 && <Button variant="danger" onClick={() => setDialog({ kind: "delete-list" })}>Delete the list</Button>}
            {write && <Button onClick={() => setDialog({ kind: "record" })}><Plus aria-hidden className="size-4" /> Add a record</Button>}
          </div>
        )}
      />
      <div className="glass-plate mb-4 max-w-md rounded-xl p-4"><SearchField label="Search these records" value={url.get("q")} onSearch={(q) => url.set({ q })} /></div>
      <Card>
        <QueryState query={items}>
          {(data) => data.items.length === 0 ? (
            <EmptyState title={url.get("q") ? "Nothing found" : "No records yet"}>{!url.get("q") && "People and AI employees of the department can add them."}</EmptyState>
          ) : (
            <>
              <ul className="divide-line divide-y">
                {data.items.map((record) => (
                  <li key={record.id} className="px-4 py-4 text-sm sm:px-5">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <h2 className="min-w-0 pt-2 text-base font-semibold wrap-break-word">{record.title}</h2>
                      <div className="flex">
                        {write && <Button variant="quiet" aria-label={`Change ${record.title}`} onClick={() => setDialog({ kind: "record", record })}><Pencil aria-hidden className="size-4" /> Change</Button>}
                        {manage && <Button variant="quiet" aria-label={`Delete ${record.title}`} onClick={() => setDialog({ kind: "delete", record })}><Trash2 aria-hidden className="size-4" /></Button>}
                      </div>
                    </div>
                    <dl className="mt-1 grid grid-cols-2 gap-x-6 gap-y-2 md:grid-cols-4">
                      {register.fields.filter((field) => field.key in record.values).map((field) => (
                        <div key={field.key} className="min-w-0"><dt className="text-muted">{field.name}</dt><dd className="wrap-break-word whitespace-pre-line">{shown(field, record.values[field.key]!)}</dd></div>
                      ))}
                    </dl>
                    <p className="text-muted mt-2 wrap-break-word">{record.version > 1 ? "Changed" : "Added"} by {record.updated_by_name}, {formatDateTime(record.updated_at, workspace.timezone)}</p>
                  </li>
                ))}
              </ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
      {dialog?.kind === "record" && <RecordDialog register={register} record={dialog.record} onClose={close} />}
      {dialog?.kind === "delete" && dialog.record && <DeleteRecord record={dialog.record} onClose={close} />}
      {dialog?.kind === "list" && <RegisterDialog register={register} onClose={close} />}
      {dialog?.kind === "delete-list" && <DeleteRegister register={register} onClose={close} />}
    </>
  );
}

function RecordDialog({ register, record, onClose }: { register: Register; record?: RecordItem; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const path = { workspace_id: workspace.id, register_id: register.id };
  const save = useSave({
    save: (values: FormValues) => {
      const body = {
        title: values.text("title"),
        values: Object.fromEntries(register.fields.map(({ key, kind }) => [key, values.text(`field.${key}`) === "" ? null : kind === "number" ? values.number(`field.${key}`) : values.text(`field.${key}`)])),
      };
      return unwrap(record
        ? api.PUT("/v1/workspaces/{workspace_id}/registers/{register_id}/records/{record_id}", { params: { path: { ...path, record_id: record.id } }, body: { ...body, version: record.version } })
        : api.POST("/v1/workspaces/{workspace_id}/registers/{register_id}/records", { params: { path }, body }));
    },
    message: "Record saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={record ? "Change the record" : `Add to ${register.name}`} submit="Save record" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Title" name="title" defaultValue={record?.title} maxLength={200} required />
      {register.fields.map((field) => {
        const common = { label: field.name, name: `field.${field.key}`, defaultValue: record?.values[field.key] ?? "", required: field.required };
        if (field.kind === "choice") return <SelectField key={field.key} {...common} placeholder="Not set" options={(field.options ?? []).map((value) => ({ value, label: value }))} />;
        if (field.kind === "date" || field.kind === "number") return <TextField key={field.key} {...common} type={field.kind} step={field.kind === "number" ? "any" : undefined} />;
        return <TextArea key={field.key} {...common} rows={2} maxLength={2000} />;
      })}
    </FormDialog>
  );
}

function DeleteRecord({ record, onClose }: { record: RecordItem; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/registers/{register_id}/records/{record_id}", { params: { path: { workspace_id: workspace.id, register_id: record.register_id, record_id: record.id } } })),
    message: "Record deleted", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Delete this record?" submit="Delete" tone="danger" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm wrap-break-word">“{record.title}” is deleted for everyone. You can&apos;t undo this.</p>
    </FormDialog>
  );
}

function DeleteRegister({ register, onClose }: { register: Register; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/registers/{register_id}", { params: { path: { workspace_id: workspace.id, register_id: register.id } } })),
    message: "List deleted", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Delete this list?" submit="Delete" tone="danger" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm wrap-break-word">“{register.name}” is empty and goes away for everyone.</p>
    </FormDialog>
  );
}

const newField = (): FieldDraft => ({ id: crypto.randomUUID(), key: "", name: "", kind: "text", required: false, options: "" });

function RegisterDialog({ register, onClose }: { register?: Register; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const departments = useDepartmentOptions(register && { id: register.department_id, name: register.department_name });
  const [department, setDepartment] = useState(register?.department_id ?? "");
  const [fields, setFields] = useState<FieldDraft[]>(() => (register ? toDrafts(register.fields) : [newField()]));
  const set = (id: string, change: Partial<FieldDraft>) => setFields((current) => current.map((field) => (field.id === id ? { ...field, ...change } : field)));
  const save = useSave({
    save: (values: FormValues) => {
      const body = {
        name: values.text("name"), description: values.text("description"), department_id: department,
        visibility: values.text("visibility") as Register["visibility"], fields: toFields(fields),
      };
      return unwrap(register
        ? api.PUT("/v1/workspaces/{workspace_id}/registers/{register_id}", { params: { path: { workspace_id: workspace.id, register_id: register.id } }, body })
        : api.POST("/v1/workspaces/{workspace_id}/registers", { params: { path: { workspace_id: workspace.id } }, body }));
    },
    message: "List saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={register ? "Change the list" : "New list of records"} submit="Save list" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Name" name="name" defaultValue={register?.name} minLength={2} maxLength={80} required />
      <TextArea label="What it is for" name="description" rows={2} defaultValue={register?.description} maxLength={500} hint="Its AI employee reads this too" />
      <SelectField label="Department" placeholder="Choose a department" options={departments} value={department} onChange={(e) => setDepartment(e.target.value)} required />
      <SelectField label="Who can see it" name="visibility" defaultValue={register?.visibility ?? "department"} options={[{ value: "department", label: "Only its department" }, { value: "company", label: "Everyone who can see records" }]} hint="Only its department adds and changes records, and administrators" />
      <fieldset>
        <legend className="text-sm font-medium">What to write down</legend>
        <ul className="mt-2 space-y-3">
          {fields.map((field, index) => (
            <li key={field.id} className="border-line grid gap-3 rounded-lg border p-3 sm:grid-cols-2">
              <TextField label={`Field ${index + 1}`} value={field.name} onChange={(e) => set(field.id, { name: e.target.value })} maxLength={60} required />
              <SelectField label="Kind" options={Object.entries(KINDS).map(([value, label]) => ({ value, label }))} value={field.kind} disabled={Boolean(field.key)} onChange={(e) => set(field.id, { kind: e.target.value as FieldDraft["kind"] })} />
              {field.kind === "choice" && <div className="sm:col-span-2"><TextArea label="Choices" rows={3} value={field.options} onChange={(e) => set(field.id, { options: e.target.value })} hint="One per line, at least two" required /></div>}
              <Checkbox label="Always needed" checked={field.required} onChange={(e) => set(field.id, { required: e.target.checked })} />
              {fields.length > 1 && <Button variant="quiet" className="justify-self-start" aria-label={`Remove field ${index + 1}`} onClick={() => setFields(fields.filter(({ id }) => id !== field.id))}><Trash2 aria-hidden className="size-4" /> Remove</Button>}
            </li>
          ))}
        </ul>
        {fields.length < 30 && <Button variant="secondary" className="mt-3" onClick={() => setFields([...fields, newField()])}><Plus aria-hidden className="size-4" /> Add a field</Button>}
      </fieldset>
      {register && <p className="text-muted text-sm">A field you remove disappears from every record. Its kind can&apos;t change once it exists.</p>}
    </FormDialog>
  );
}
