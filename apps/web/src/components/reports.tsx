"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus, Printer } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Card, EmptyState, PageHeader } from "@ui/feedback";
import { TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay, today } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap } from "@/lib/api/client";
import { reportQuery, reportsQuery, workspaceKey } from "@/lib/api/queries";

const PAGE_SIZE = 20;

export function Reports() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [creating, setCreating] = useState(false);
  const reports = useQuery(reportsQuery(workspace.id, { page: url.page, page_size: PAGE_SIZE }));
  return (
    <>
      <PageHeader
        title="Reports" description="Snapshots of recorded activity. A saved report never changes."
        action={can("reports.create") && open && <Button onClick={() => setCreating(true)}><Plus aria-hidden className="size-4" /> New report</Button>}
      />
      <Card>
        <QueryState query={reports}>
          {(data) => data.items.length === 0 ? (
            <EmptyState title="No reports yet" />
          ) : (
            <>
              <ul className="divide-line divide-y">
                {data.items.map((report) => (
                  <li key={report.id}>
                    <Link href={`/w/${workspace.id}/reports/${report.id}`} className="hover:bg-sunken block px-4 py-3 text-sm">
                      <span className="block font-medium">Company activity, {formatDay(report.period_start)} to {formatDay(report.period_end)}</span>
                      <span className="text-muted">Created by {report.created_by_name}, {formatDateTime(report.created_at, workspace.timezone)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
      {creating && <CreateReport onClose={() => setCreating(false)} />}
    </>
  );
}

function CreateReport({ onClose }: { onClose: () => void }) {
  const { workspace } = useWorkspace();
  const router = useRouter();
  const [from, setFrom] = useState(() => today(workspace.timezone, -29));
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/reports", {
      params: { path: { workspace_id: workspace.id } },
      body: { kind: "company_activity", period_start: values.text("period_start"), period_end: values.text("period_end") },
    })),
    message: "Report created",
    refresh: workspaceKey(workspace.id),
    onDone: (report) => router.push(`/w/${workspace.id}/reports/${report.id}`),
  });
  return (
    <FormDialog title="New company activity report" submit="Create report" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <div className="grid grid-cols-2 gap-4">
        <TextField label="From" name="period_start" type="date" value={from} onChange={(e) => setFrom(e.target.value)} required />
        <TextField label="To" name="period_end" type="date" min={from} defaultValue={today(workspace.timezone)} required />
      </div>
      <p className="text-muted text-sm">Counts tasks, approvals, messages and documents. Dates use {workspace.timezone.replaceAll("_", " ")} time.</p>
    </FormDialog>
  );
}

export function ReportView({ reportId }: { reportId: string }) {
  const { workspace } = useWorkspace();
  const report = useQuery(reportQuery(workspace.id, reportId));
  return (
    <>
      <Link href={`/w/${workspace.id}/reports`} className={`${buttonClass("quiet")} mb-2 -ml-4 print:hidden`}>All reports</Link>
      <QueryState query={report}>
        {({ data, ...info }) => (
          <>
            <PageHeader
              title="Company activity"
              description={`${workspace.name}, ${formatDay(info.period_start)} to ${formatDay(info.period_end)} (${info.timezone.replaceAll("_", " ")} time)`}
              action={<Button variant="secondary" className="print:hidden" onClick={() => window.print()}><Printer aria-hidden className="size-4" /> Print</Button>}
            />
            <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
              {([
                ["Tasks created", data.tasks_created], ["Tasks completed", data.tasks_completed],
                ["Approvals asked for", data.approvals_requested], ["Approved", data.approvals_approved],
                ["Rejected", data.approvals_rejected], ["Messages sent", data.messages_sent],
                ["Documents uploaded", data.documents_uploaded],
              ] as const).map(([label, value]) => (
                <div key={label} className="border-line bg-surface rounded-xl border p-4">
                  <dt className="text-muted text-sm">{label}</dt><dd className="mt-1 text-2xl font-semibold">{value.toLocaleString("en")}</dd>
                </div>
              ))}
            </dl>
            <Card className="mt-6">
              <h2 className="px-4 pt-4 font-semibold">Tasks by department</h2>
              {data.departments.length === 0 ? <EmptyState title="No tasks in this period" /> : (
                <table className="mt-2 w-full table-fixed text-sm">
                  <thead className="border-line border-b text-left"><tr><th scope="col" className="px-4 py-2">Department</th><th scope="col" className="w-24 py-2">Created</th><th scope="col" className="w-28 py-2">Completed</th></tr></thead>
                  <tbody className="divide-line divide-y tabular-nums">
                    {data.departments.map((d) => (
                      <tr key={d.name}><th scope="row" className="px-4 py-2 text-left font-normal wrap-break-word">{d.name}</th><td>{d.tasks_created}</td><td>{d.tasks_completed}</td></tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
            <p className="text-muted mt-4 text-sm">Created by {info.created_by_name}, {formatDateTime(info.created_at, info.timezone)}. Counted from records in Imboni; documents deleted before then aren&apos;t included.</p>
          </>
        )}
      </QueryState>
    </>
  );
}
