"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { AVAILABILITY, useCatalogue } from "@/components/agent-fields";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Card, Notice } from "@ui/feedback";
import { TextArea } from "@ui/field";
import { QueryState } from "@ui/query-state";
import { api, unwrap, type AgentProfile } from "@/lib/api/client";
import { previewQuery } from "@/lib/api/queries";

/** Shows exactly what the AI employee will be told, and lets someone try it. */
export function AgentStudio({ profile }: { profile: AgentProfile }) {
  const { workspace } = useWorkspace();
  const preview = useQuery(previewQuery(workspace.id, profile));
  return (
    <div className="space-y-6">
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
        <h2 className="font-semibold">Try it</h2>
        <p className="text-muted text-sm">Ask one question. It can&apos;t use tools or take any action, and the conversation isn&apos;t saved.</p>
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
          <TextArea label={`Ask ${profile.display_name || "a question"}`} rows={2} value={message} onChange={(e) => setMessage(e.target.value)} maxLength={4000} required />
          <Button type="submit" busy={test.isPending}>Ask</Button>
          <p className="text-muted text-sm">Your company can make {catalogue.ai_requests_per_day} AI requests a day.</p>
        </form>
      )}
      <div aria-live="polite">
        {test.error && <Notice tone="error">{test.error.message}</Notice>}
        {test.data && (
          <div className="bg-sunken rounded-lg p-4 text-sm">
            <p className="wrap-break-word whitespace-pre-line">{test.data.answer}</p>
            <p className="text-muted mt-2">{test.data.simulated ? "Simulated: a test stand-in wrote this, not a real AI service." : `Written by ${test.data.model}. Check it before you rely on it.`}</p>
          </div>
        )}
      </div>
    </Card>
  );
}
