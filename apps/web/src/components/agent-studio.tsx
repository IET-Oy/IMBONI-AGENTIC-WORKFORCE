"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { PermissionList } from "@/components/agent-assistant";
import { AVAILABILITY, useCatalogue } from "@/components/agent-fields";
import { PassageList } from "@/components/documents";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, Notice } from "@ui/feedback";
import { TextArea, TextField } from "@ui/field";
import { QueryState } from "@ui/query-state";
import { api, unwrap, type AgentProfile } from "@/lib/api/client";
import { previewQuery } from "@/lib/api/queries";
import { RULES } from "@/lib/ai";

/** Shows exactly what the AI employee will be told, and lets someone try it. */
export function AgentStudio({ profile }: { profile: AgentProfile }) {
  const { workspace } = useWorkspace();
  const preview = useQuery(previewQuery(workspace.id, profile));
  return (
    <div className="space-y-6">
      <div className="grid items-start gap-6 xl:grid-cols-2">
        <Card className="p-4 sm:p-5">
          <h2 className="font-semibold">What it may do</h2>
          <p className="text-muted mb-1 text-sm">Checked by the same rules that decide about real work.</p>
          <PermissionList profile={profile} />
        </Card>
        <TestSearch key={JSON.stringify([profile.document_ids, profile.department_id])} profile={profile} />
      </div>
      <TestConversation key={JSON.stringify(profile)} profile={profile} />
      <Card className="p-4 sm:p-5">
        <h2 className="font-semibold">What it will be told</h2>
        <p className="text-muted mb-3 text-sm">Put together from the profile and your company&apos;s limits.</p>
        <QueryState query={preview}>
          {(data) => <pre className="bg-sunken max-h-96 overflow-y-auto rounded-lg p-4 font-sans text-sm wrap-break-word whitespace-pre-wrap" tabIndex={0}>{data.instructions}</pre>}
        </QueryState>
      </Card>
    </div>
  );
}

/** Looks in the company's files with this profile's access, without asking an AI for an answer. */
function TestSearch({ profile }: { profile: AgentProfile }) {
  const { workspace, can } = useWorkspace();
  const [query, setQuery] = useState("");
  const search = useMutation({
    mutationFn: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/agent-studio/search", { params: { path: { workspace_id: workspace.id } }, body: { profile, query } })),
  });
  if (!can("documents.read")) return null;
  return (
    <Card className="space-y-4 p-4 sm:p-5">
      <div>
        <h2 className="font-semibold">What it can find</h2>
        <p className="text-muted text-sm">Searches only the files that this profile, its department or every AI employee was given, and that you may see too.</p>
      </div>
      {!profile.tools.includes("documents.search") && <Notice>It doesn&apos;t have the tool “Search documents”, so it can&apos;t use this in its work yet.</Notice>}
      <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); search.mutate(); }}>
        <TextField label="Look for" value={query} onChange={(e) => setQuery(e.target.value)} minLength={2} maxLength={300} required />
        <Button type="submit" variant="secondary" busy={search.isPending}>Search its files</Button>
      </form>
      <div aria-live="polite" className="space-y-3 empty:hidden">
        {search.error && <Notice tone="error">{search.error.message}</Notice>}
        {search.data?.note && <Notice tone="warn">{search.data.note}</Notice>}
        {search.data && (search.data.passages.length > 0 ? <PassageList passages={search.data.passages} /> : <p className="text-muted text-sm">Nothing found that it may read.</p>)}
      </div>
    </Card>
  );
}

function TestConversation({ profile }: { profile: AgentProfile }) {
  const { workspace } = useWorkspace();
  const catalogue = useCatalogue();
  const usable = (p: { status: string; enabled: boolean }) => p.enabled && ["implemented", "simulated"].includes(p.status);
  // Without a chosen model, Imboni picks one from any allowed provider.
  const provider = catalogue?.providers.find((p) => (profile.model_provider ? p.code === profile.model_provider : usable(p)));
  const [message, setMessage] = useState("");
  const test = useMutation({
    mutationFn: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/agent-studio/test", { params: { path: { workspace_id: workspace.id } }, body: { profile, message } })),
  });
  return (
    <Card className="space-y-4 p-4 sm:p-5">
      <div>
        <h2 className="font-semibold">Give it a sample task</h2>
        <p className="text-muted text-sm">It really searches your documents. Every other tool only shows what would happen: nothing is done, sent or saved.</p>
      </div>
      {!catalogue ? null : !provider ? (
        <Notice>No AI service is connected, so you can&apos;t try it yet. An administrator can add a key under AI settings.</Notice>
      ) : !usable(provider) ? (
        <Notice>
          {provider.name} is {provider.enabled ? AVAILABILITY[provider.status].toLowerCase() : "not allowed by your company"}, so you can&apos;t try it yet.{" "}
          An administrator can change that under AI settings.
        </Notice>
      ) : (
        <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); test.mutate(); }}>
          <TextArea label={`Ask ${profile.display_name || "a question"}`} hint="A question or a small task, as you would give it in real work." rows={2} value={message} onChange={(e) => setMessage(e.target.value)} maxLength={4000} required />
          <Button type="submit" busy={test.isPending}>Ask</Button>
          <p className="text-muted text-sm">Your company can make {catalogue.ai_requests_per_day} AI requests a day.</p>
        </form>
      )}
      <div aria-live="polite">
        {test.error && <Notice tone="error">{test.error.message}</Notice>}
        {test.data && (
          <div className="bg-sunken space-y-4 rounded-lg p-4 text-sm">
            {test.data.steps.length > 0 && (
              <ol aria-label="What it did" className="divide-line divide-y">
                {test.data.steps.map((taken, index) => (
                  <li key={index} className="space-y-1 pb-3 not-first:pt-3">
                    <p className="flex flex-wrap items-center justify-between gap-2"><span className="font-medium">{taken.name}</span><Badge tone={taken.ran ? "good" : "neutral"}>{taken.ran ? "Really done" : RULES[taken.rule]}</Badge></p>
                    <p className="text-muted wrap-break-word">{taken.summary}.</p>
                    {taken.passages.length > 0 && <PassageList passages={taken.passages} />}
                  </li>
                ))}
              </ol>
            )}
            <p className="wrap-break-word whitespace-pre-line">{test.data.answer}</p>
            <p className="text-muted mt-2">{test.data.simulated ? "Simulated: a test stand-in wrote this, not a real AI service." : `Written by ${test.data.model}. Check it before you rely on it.`}</p>
          </div>
        )}
      </div>
    </Card>
  );
}
