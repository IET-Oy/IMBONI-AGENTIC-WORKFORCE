"use client";
import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice } from "@ui/feedback";
import { TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave } from "@ui/use-save";
import { api, unwrap, type Agent, type AgentMemory } from "@/lib/api/client";
import { memoriesQuery } from "@/lib/api/queries";

export function Memory({ agent, manage }: { agent: Agent; manage: boolean }) {
  const { workspace } = useWorkspace();
  const form = useRef<HTMLFormElement>(null);
  const query = memoriesQuery(workspace.id, agent.id);
  const memories = useQuery(query);
  const add = useSave({
    save: (content: string) => unwrap(api.POST("/v1/workspaces/{workspace_id}/agents/{agent_id}/memories", {
      params: { path: { workspace_id: workspace.id, agent_id: agent.id } }, body: { content },
    })),
    message: "Note saved", refresh: query.queryKey, onDone: () => form.current?.reset(),
  });
  return (
    <Card>
      <div className="p-4 sm:p-5">
        <h2 className="font-semibold">What it remembers</h2>
        <p className="text-muted text-sm">A note for one task is used only there. A note it suggests for all its work isn&apos;t used until a person accepts it.</p>
        {manage && (
          <form ref={form} className="mt-4 space-y-3" onSubmit={(event) => { event.preventDefault(); add.mutate(String(new FormData(event.currentTarget).get("content")).trim()); }}>
            {add.error && <Notice tone="error">{add.error.message}</Notice>}
            <TextArea label="Add a note for all its work" name="content" rows={2} minLength={2} maxLength={1000} required />
            <Button type="submit" variant="secondary" busy={add.isPending}>Save note</Button>
          </form>
        )}
      </div>
      <QueryState query={memories}>
        {(data) => data.length === 0 ? <EmptyState title="No notes yet" /> : (
          <ul className="divide-line border-line divide-y border-t">{data.map((memory) => <Note key={memory.id} agent={agent} memory={memory} manage={manage} />)}</ul>
        )}
      </QueryState>
    </Card>
  );
}

function Note({ agent, memory, manage }: { agent: Agent; memory: AgentMemory; manage: boolean }) {
  const { workspace } = useWorkspace();
  const path = { params: { path: { workspace_id: workspace.id, agent_id: agent.id, memory_id: memory.id } } };
  const refresh = memoriesQuery(workspace.id, agent.id).queryKey;
  const accept = useSave({ save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/agents/{agent_id}/memories/{memory_id}/accept", path)), message: "Note accepted", refresh });
  const remove = useSave({ save: () => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/agents/{agent_id}/memories/{memory_id}", path)), message: "Note deleted", refresh });
  const keep = useSave({
    save: (expires_on: string | null) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/agents/{agent_id}/memories/{memory_id}/expiry", { ...path, body: { expires_on } })),
    message: "Saved how long to keep it", refresh, onDone: () => setChoosing(false),
  });
  const [choosing, setChoosing] = useState(false);
  const error = accept.error ?? remove.error;
  return (
    <li className="space-y-2 px-4 py-3 text-sm sm:px-5">
      <p className="wrap-break-word whitespace-pre-line">{memory.content}</p>
      <p className="text-muted flex flex-wrap items-center gap-2">
        <Badge tone={memory.status === "suggested" ? "warn" : "neutral"}>{memory.status === "suggested" ? "Suggested" : memory.task_id ? "One task" : "All its work"}</Badge>
        <span className="wrap-break-word">{memory.task_title && `${memory.task_title} · `}{memory.written_by}, {formatDateTime(memory.created_at, workspace.timezone)}</span>
      </p>
      <p className="text-muted wrap-break-word">
        {memory.expires_on ? `Forgotten on ${formatDay(memory.expires_on)}` : memory.status === "suggested" ? "Not used yet" : "Kept until someone deletes it"}
        {memory.sources.length > 0 && ` · Noted from ${memory.sources.join(", ")}`}
      </p>
      {error && <Notice tone="error">{error.message}</Notice>}
      {manage && (
        <div className="flex gap-2">
          {memory.status === "suggested" && <Button variant="secondary" busy={accept.isPending} onClick={() => accept.mutate()}>Accept</Button>}
          {memory.status !== "suggested" && <Button variant="quiet" onClick={() => setChoosing(true)}>Change how long<span className="sr-only"> this note is kept</span></Button>}
          <Button variant="quiet" busy={remove.isPending} onClick={() => remove.mutate()}>Delete<span className="sr-only"> this note</span></Button>
        </div>
      )}
      {choosing && (
        <FormDialog title="How long should it be kept?" submit="Save" saving={keep} onSubmit={(values) => keep.mutate(values.id("expires_on"))} onClose={() => setChoosing(false)}>
          <TextField label="Forget it on" name="expires_on" type="date" defaultValue={memory.expires_on ?? ""} hint="Leave empty to keep it until someone deletes it." />
        </FormDialog>
      )}
    </li>
  );
}
