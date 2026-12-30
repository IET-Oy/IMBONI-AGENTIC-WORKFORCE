"use client";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Paperclip, Plus, Send } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Card, EmptyState, ErrorState, Loading, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Channel, type Message } from "@/lib/api/client";
import { splitMentions } from "@/lib/agent-profile";
import { channelsQuery, workspaceKey } from "@/lib/api/queries";
import { uploadDocument } from "@/lib/documents";

export function Messages() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [editing, setEditing] = useState<Channel | "new">();
  const channels = useQuery(channelsQuery(workspace.id));
  const manage = can("channels.manage") && open;
  return (
    <>
      <PageHeader
        title="Messages" description="Channels for the whole company."
        action={manage && <Button onClick={() => setEditing("new")}><Plus aria-hidden className="size-4" /> New channel</Button>}
      />
      <QueryState query={channels}>
        {(list) => {
          const current = list.find((c) => c.id === url.get("channel")) ?? list[0];
          if (!current) return <EmptyState title="No channels yet" />;
          const name = (c: Channel) => `# ${c.name}${c.is_archived ? " (archived)" : ""}`;
          return (
            <div className="grid gap-4 md:grid-cols-[14rem_1fr]">
              <div className="md:hidden">
                <SelectField label="Channel" value={current.id} options={list.map((c) => ({ value: c.id, label: name(c) }))} onChange={(e) => url.set({ channel: e.target.value })} />
              </div>
              <ul className="glass-plate hidden space-y-1 self-start rounded-xl p-2 md:block" aria-label="Channels">
                {list.map((c) => (
                  <li key={c.id}>
                    <button
                      type="button" aria-current={c.id === current.id || undefined} onClick={() => url.set({ channel: c.id })}
                      className="hover:bg-sunken aria-current:bg-selected aria-current:text-ink min-h-11 w-full rounded-lg px-3 text-left text-sm font-medium wrap-break-word"
                    >
                      {name(c)}
                    </button>
                  </li>
                ))}
              </ul>
              <ChannelView key={current.id} channel={current} onEdit={manage ? () => setEditing(current) : undefined} />
            </div>
          );
        }}
      </QueryState>
      {editing && (
        <ChannelDialog
          channel={editing === "new" ? undefined : editing} onClose={() => setEditing(undefined)}
          onCreated={(id) => url.set({ channel: id })}
        />
      )}
    </>
  );
}

function ChannelView({ channel, onEdit }: { channel: Channel; onEdit?: () => void }) {
  const { workspace, me, can, open } = useWorkspace();
  const form = useRef<HTMLFormElement>(null);
  const path = { workspace_id: workspace.id, channel_id: channel.id };
  const key = [...workspaceKey(workspace.id), "messages", channel.id];
  const messages = useInfiniteQuery({
    queryKey: key,
    initialPageParam: undefined as number | undefined,
    queryFn: ({ pageParam }) =>
      unwrap(api.GET("/v1/workspaces/{workspace_id}/channels/{channel_id}/messages", { params: { path, query: { before: pageParam } } })),
    getNextPageParam: (last) => (last.has_more ? last.items.at(-1)?.id : undefined),
    refetchInterval: 5_000,
  });
  const send = useSave({
    save: async ({ body, files }: { body: string; files: File[] }) => {
      const document_ids: string[] = [];
      for (const file of files) document_ids.push((await uploadDocument(workspace.id, file, { origin: "conversation" })).id);
      return unwrap(api.POST("/v1/workspaces/{workspace_id}/channels/{channel_id}/messages", { params: { path }, body: { body, document_ids } }));
    },
    message: "Message sent",
    refresh: key,
    onDone: () => form.current?.reset(),
  });
  const items = messages.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <Card className="flex min-w-0 flex-col">
      <div className="border-line flex items-center justify-between gap-3 border-b px-4 py-2">
        <div className="min-w-0 py-1.5">
          <h2 className="font-semibold wrap-break-word"># {channel.name}</h2>
          {channel.description && <p className="text-muted text-sm wrap-break-word">{channel.description}</p>}
        </div>
        {onEdit && <Button variant="quiet" onClick={onEdit}>Edit</Button>}
      </div>
      {messages.error && !messages.data ? (
        <ErrorState error={messages.error} retry={() => messages.refetch()} />
      ) : !messages.data ? (
        <Loading />
      ) : items.length === 0 ? (
        <EmptyState title="No messages yet" />
      ) : (
        // Reversed, so the newest message stays in view at the bottom.
        <div role="log" aria-label={`Messages in ${channel.name}`} tabIndex={0} className="flex max-h-[55dvh] flex-col-reverse gap-4 overflow-y-auto p-4 text-sm">
          {items.map((message) => (
            <article key={message.id}>
              <p>
                <strong className="font-semibold">{message.author_label}</strong>{message.author_user_id === me.id && " (you)"}{" "}
                <time dateTime={message.created_at} className="text-muted">{formatDateTime(message.created_at, workspace.timezone)}</time>
              </p>
              <MessageBody message={message} />
              {message.attachments.length > 0 && (
                <ul className="mt-1 flex flex-wrap gap-x-4" aria-label="Attached files">
                  {message.attachments.map((f) => <li key={f.id}><Link href={`/w/${workspace.id}/documents/${f.id}`} className="text-brand inline-flex items-center gap-1 py-1 font-medium wrap-break-word underline underline-offset-4"><Paperclip aria-hidden className="size-4 shrink-0" /> {f.name}</Link></li>)}
                </ul>
              )}
            </article>
          ))}
          {messages.hasNextPage && (
            <Button variant="secondary" className="shrink-0 self-center" busy={messages.isFetchingNextPage} onClick={() => messages.fetchNextPage()}>Show earlier messages</Button>
          )}
        </div>
      )}
      <div className="border-line mt-auto border-t p-4">
        {channel.is_archived ? (
          <p className="text-muted text-sm">This channel is archived.</p>
        ) : can("messages.send") && open ? (
          <form
            ref={form} className="space-y-3"
            onSubmit={(event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              const body = String(data.get("body")).trim();
              const files = data.getAll("files").filter((f): f is File => f instanceof File && f.size > 0);
              if (body) send.mutate({ body, files });
            }}
          >
            {messages.error && messages.data && <Notice tone="warn">New messages aren&apos;t loading. {messages.error.message}</Notice>}
            {send.error && <Notice tone="error">{send.error.message}</Notice>}
            <TextArea label={`Message # ${channel.name}`} name="body" rows={2} maxLength={8000} hint="Mention an AI employee with its #hashtag. It doesn't answer here: give it a task instead." required />
            {can("documents.upload") && can("documents.read") && <TextField label="Attach files" name="files" type="file" multiple hint="They belong to this conversation, not to the library." />}
            <Button type="submit" busy={send.isPending}><Send aria-hidden className="size-4" /> Send</Button>
          </form>
        ) : (
          <p className="text-muted text-sm">You can read this channel, but not write in it.</p>
        )}
      </div>
    </Card>
  );
}

/** Links each hashtag to the AI employee it meant, whatever that one is called now. */
export function MessageBody({ message }: { message: Pick<Message, "body" | "mentions"> }) {
  const { workspace } = useWorkspace();
  return (
    <p className="wrap-break-word whitespace-pre-line">
      {splitMentions(message.body, message.mentions).map((part, i) => typeof part === "string" ? part : (
        <Link key={i} href={`/w/${workspace.id}/agents/${part.mention.agent_id}`} title={part.mention.display_name} className="text-brand font-medium underline underline-offset-4">{part.text}</Link>
      ))}
    </p>
  );
}

function ChannelDialog({ channel, onClose, onCreated }: { channel?: Channel; onClose: () => void; onCreated: (id: string) => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(channel
      ? api.PATCH("/v1/workspaces/{workspace_id}/channels/{channel_id}", {
          params: { path: { workspace_id: workspace.id, channel_id: channel.id } },
          body: { description: values.text("description"), is_archived: values.checked("is_archived") },
        })
      : api.POST("/v1/workspaces/{workspace_id}/channels", {
          params: { path: { workspace_id: workspace.id } }, body: { name: values.text("name"), description: values.text("description") },
        })),
    message: channel ? "Channel saved" : "Channel created",
    refresh: workspaceKey(workspace.id),
    onDone: (saved) => { if (!channel) onCreated(saved.id); onClose(); },
  });
  return (
    <FormDialog title={channel ? `# ${channel.name}` : "New channel"} submit={channel ? "Save channel" : "Create channel"} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      {!channel && (
        <TextField label="Name" name="name" pattern="[A-Za-z0-9][A-Za-z0-9\-]{1,49}" title="Letters, numbers and hyphens, without spaces" hint="Letters, numbers and hyphens. It can't be changed later." maxLength={50} required />
      )}
      <TextField label="Description" name="description" defaultValue={channel?.description} maxLength={300} />
      {channel && <Checkbox label="Archived" hint="People can still read it, but nobody can write in it." name="is_archived" defaultChecked={channel.is_archived} />}
    </FormDialog>
  );
}
