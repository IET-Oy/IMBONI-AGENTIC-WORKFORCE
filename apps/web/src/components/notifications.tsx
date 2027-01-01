"use client";
import { useQuery } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Dialog } from "@ui/dialog";
import { EmptyState } from "@ui/feedback";
import { Button } from "@ui/button";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave } from "@ui/use-save";
import { api, unwrap, type Notification } from "@/lib/api/client";
import { notificationsQuery, workspaceKey } from "@/lib/api/queries";

/** Where the thing it is about can be seen. */
export const place = (item: Notification) => {
  const byKind: Partial<Record<Notification["kind"], string>> = {
    billing: "billing", support: "settings", harmful_file: "documents", daily_reports: "daily", weekly_report: "weekly", agents_attention: "agents",
  };
  const { information_request_id: request, workflow_run_id: flow, approval_id: approval, report_id: report, channel_id: channel, task_id: task, initiative_id: initiative, execution_id: work } = item;
  return request ? `requests/${request}` : byKind[item.kind] ?? (approval ? `approvals/${approval}` : report ? `reports/${report}` : channel ? `messages?channel=${channel}`
    : flow ? `workflows/runs/${flow}` : task ? `tasks/${task}` : initiative ? `chief/${initiative}` : work ? `work/${work}` : "schedules?tab=runs");
};

export function NewsList({ items, onOpen }: { items: Notification[]; onOpen?: () => void }) {
  const { workspace } = useWorkspace();
  return (
    <ul className="divide-line divide-y text-sm">
      {items.map((item) => (
        <li key={item.id}>
          <Link href={`/w/${workspace.id}/${place(item)}`} onClick={onOpen} className="hover:bg-sunken block px-1 py-3">
            <span className={`block wrap-break-word ${item.is_read ? "" : "font-semibold"}`}>{!item.is_read && <span className="sr-only">Unread: </span>}{item.title}</span>
            <span className="text-muted italic">{formatDateTime(item.created_at, workspace.timezone)}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function useReadAll() {
  const { workspace } = useWorkspace();
  return useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/notifications/read", { params: { path: { workspace_id: workspace.id } } })),
    message: "All marked as read", refresh: workspaceKey(workspace.id),
  });
}

export function Notifications() {
  const { workspace } = useWorkspace();
  const query = notificationsQuery(workspace.id);
  const news = useQuery(query);
  const [shown, setShown] = useState(false);
  const read = useReadAll();
  const unread = news.data?.unread ?? 0;
  return (
    <>
      <Button variant="secondary" className="relative size-11 px-0!" title="Notifications" aria-haspopup="dialog" onClick={() => { setShown(true); news.refetch(); }}>
        <Bell aria-hidden className="size-5" /> <span className="sr-only">Notifications</span>
        {unread > 0 && <span className="absolute -top-1 -right-1 rounded-full bg-[#c22f22] px-1.5 text-xs leading-5 text-white tabular-nums">{unread}<span className="sr-only"> unread</span></span>}
      </Button>
      {shown && (
        <Dialog title="Notifications" onClose={() => setShown(false)}>
          <QueryState query={news}>
            {(data) => data.items.length === 0 ? <EmptyState title="Nothing yet">You hear here when a task, a workflow or AI work needs you.</EmptyState> : (
              <>
                <NewsList items={data.items} onOpen={() => setShown(false)} />
                {data.unread > 0 && <Button variant="secondary" className="mt-4" busy={read.isPending} onClick={() => read.mutate()}>Mark all as read</Button>}
              </>
            )}
          </QueryState>
          <Link href={`/w/${workspace.id}/notifications`} onClick={() => setShown(false)} className="text-brand mt-3 inline-flex min-h-11 items-center text-sm font-semibold underline underline-offset-4">All notifications and settings</Link>
        </Dialog>
      )}
    </>
  );
}
