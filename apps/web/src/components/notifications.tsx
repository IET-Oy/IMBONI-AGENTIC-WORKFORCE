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
import { notificationsQuery } from "@/lib/api/queries";

const place = (item: Notification) =>
  item.information_request_id ? `requests/${item.information_request_id}` : item.kind === "billing" ? "billing" : item.kind === "support" ? "settings" : item.kind === "harmful_file" ? "documents" : item.kind === "daily_reports" ? "daily" : item.kind === "weekly_report" ? "weekly" : item.workflow_run_id ? `workflows/runs/${item.workflow_run_id}` : item.task_id ? `tasks/${item.task_id}`
    : item.initiative_id ? `chief/${item.initiative_id}` : `work/${item.execution_id}`;

export function Notifications() {
  const { workspace } = useWorkspace();
  const query = notificationsQuery(workspace.id);
  const news = useQuery(query);
  const [shown, setShown] = useState(false);
  const read = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/notifications/read", { params: { path: { workspace_id: workspace.id } } })),
    message: "All marked as read", refresh: query.queryKey,
  });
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
                <ul className="divide-line divide-y text-sm">
                  {data.items.map((item) => (
                    <li key={item.id}>
                      <Link href={`/w/${workspace.id}/${place(item)}`} onClick={() => setShown(false)} className="hover:bg-sunken block py-3">
                        <span className={`block wrap-break-word ${item.is_read ? "" : "font-semibold"}`}>{!item.is_read && <span className="sr-only">Unread: </span>}{item.title}</span>
                        <span className="text-muted italic">{formatDateTime(item.created_at, workspace.timezone)}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
                {data.unread > 0 && <Button variant="secondary" className="mt-4" busy={read.isPending} onClick={() => read.mutate()}>Mark all as read</Button>}
              </>
            )}
          </QueryState>
        </Dialog>
      )}
    </>
  );
}
