"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { CircleCheck, LayoutGrid, Undo2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { DRAG_TYPE, ICONS, WorkflowCanvas } from "@/components/workflow-canvas";
import { StepForm } from "@/components/workflow-step-form";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Card, EmptyState, Notice } from "@ui/feedback";
import { Segmented } from "@ui/segmented";
import type { Graph } from "@/lib/api/client";
import { workflowCheckQuery } from "@/lib/api/queries";
import { addStep, arrange, inOrder, KINDS, PORT_NAMES, removeSteps, type Kind } from "@/lib/workflow";

const GROUPS = ["Start", "Do", "Decide", "Finish"] as const;
const VIEWS = [["drawing", "Drawing"], ["list", "List"]] as const;

/** The draft while someone works on it, with the way back. */
export function useDraft(saved: Graph) {
  const [graph, setGraph] = useState(saved);
  const [past, setPast] = useState<Graph[]>([]);
  const [moving, setMoving] = useState(false);
  return {
    graph,
    canUndo: past.length > 0,
    // One drag is one change, however many positions it passes.
    change(next: Graph, nowMoving = false) {
      if (next === graph) return;
      if (!moving) setPast([...past.slice(-49), graph]);
      setMoving(nowMoving);
      setGraph(next);
    },
    undo() {
      setGraph(past.at(-1) ?? graph);
      setPast(past.slice(0, -1));
      setMoving(false);
    },
  };
}
export type Draft = ReturnType<typeof useDraft>;

export function WorkflowBuilder({ draft }: { draft: Draft }) {
  const { workspace } = useWorkspace();
  const { graph } = draft;
  const [selected, setSelected] = useState<string>();
  const [view, setView] = useState<"drawing" | "list">("drawing");
  // Tidying up draws it anew, so everything is in view again.
  const [tidied, setTidied] = useState(0);
  // Checked shortly after the last change, not at every key.
  const [settled, setSettled] = useState(graph);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(graph), 500);
    return () => clearTimeout(timer);
  }, [graph]);
  const check = useQuery({ ...workflowCheckQuery(workspace.id, settled), placeholderData: keepPreviousData, staleTime: 30_000, gcTime: 60_000 });
  const problems = useMemo(() => check.data ?? [], [check.data]);
  const marked = useMemo(() => new Set(problems.flatMap((p) => p.node_id ?? [])), [problems]);
  const node = graph.nodes.find((n) => n.id === selected);
  const add = (kind: Kind, at?: { x: number; y: number }) => {
    const made = addStep(graph, kind, { after: at ? undefined : selected, at });
    draft.change(made.graph);
    setSelected(made.id);
  };
  const remove = (id: string) => { draft.change(removeSteps(graph, [id])); setSelected(undefined); };
  const checking = settled !== graph || check.isFetching;
  return (
    <div className="space-y-4">
      <Palette onAdd={add} />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="-mb-4"><Segmented label="Show as" value={view} options={VIEWS} onChange={setView} /></div>
        <div className="flex gap-2">
          <Button variant="secondary" disabled={!draft.canUndo} onClick={draft.undo}><Undo2 aria-hidden className="size-4" /> Undo</Button>
          <Button variant="secondary" onClick={() => { draft.change(arrange(graph)); setTidied(tidied + 1); }}><LayoutGrid aria-hidden className="size-4" /> Tidy up</Button>
        </div>
      </div>
      <div className="grid gap-4 lg:grid-cols-[1fr_22rem] lg:items-start">
        <div className="min-w-0 space-y-4">
          {view === "drawing" ? (
            <WorkflowCanvas key={tidied} graph={graph} selected={selected} onSelect={setSelected} problems={marked} onChange={draft.change} onDropStep={add} />
          ) : <StepList graph={graph} selected={selected} problems={marked} onSelect={setSelected} />}
          <div role="status">
            {check.error ? <Notice tone="error">{check.error.message}</Notice> : problems.length === 0 ? (
              <p className="flex items-center gap-2 text-sm">{checking ? "Checking…" : <><CircleCheck aria-hidden className="text-brand size-4" /> No problems found. It can be activated.</>}</p>
            ) : (
              <Notice tone="warn">
                <p className="font-semibold">{problems.length} {problems.length === 1 ? "thing" : "things"} to finish before you can activate it</p>
                <ul className="mt-1 space-y-1">
                  {problems.map((p, i) => {
                    const at = graph.nodes.find((n) => n.id === p.node_id);
                    return <li key={i}>{at ? <><button type="button" className="min-h-6 font-semibold underline underline-offset-4" onClick={() => setSelected(at.id)}>{at.name}</button>: {p.message}</> : p.message}</li>;
                  })}
                </ul>
              </Notice>
            )}
          </div>
        </div>
        <Card className="p-4 lg:sticky lg:top-4 lg:max-h-[calc(100dvh-2rem)] lg:overflow-y-auto">
          {node ? (
            <section aria-label="Step settings">
              <div className="mb-2 flex items-start justify-between gap-2">
                <h2 className="min-w-0 pt-2 font-semibold wrap-break-word">{node.name || "Step"}</h2>
                <button type="button" aria-label="Close step settings" onClick={() => setSelected(undefined)} className="text-muted hover:bg-sunken grid size-11 shrink-0 place-items-center rounded-lg"><X aria-hidden className="size-5" /></button>
              </div>
              <StepForm key={node.id} graph={graph} node={node} problems={problems.filter((p) => p.node_id === node.id)} onChange={draft.change} onRemove={() => remove(node.id)} />
            </section>
          ) : <EmptyState title="Choose a step">Its settings appear here. New steps follow the chosen one.</EmptyState>}
        </Card>
      </div>
    </div>
  );
}

function Palette({ onAdd }: { onAdd: (kind: Kind) => void }) {
  return (
    <Card className="p-3">
      <p id="add-step" className="text-muted mb-2 text-sm">Add a step: click it, or drag it into the drawing. Connect steps by dragging from one dot to another.</p>
      <div role="group" aria-labelledby="add-step" className="flex flex-wrap gap-x-5 gap-y-2">
        {GROUPS.map((group) => (
          <div key={group} className="flex flex-wrap gap-1.5">
            {(Object.keys(KINDS) as Kind[]).filter((kind) => KINDS[kind].group === group).map((kind) => {
              const Icon = ICONS[kind];
              return (
                <button
                  key={kind} type="button" title={KINDS[kind].help} aria-label={`Add ${KINDS[kind].label}`} onClick={() => onAdd(kind)}
                  draggable onDragStart={(event) => { event.dataTransfer.setData(DRAG_TYPE, kind); event.dataTransfer.effectAllowed = "move"; }}
                  className="border-control bg-surface hover:bg-sunken inline-flex min-h-11 items-center gap-2 rounded-lg border px-3 text-sm font-medium"
                >
                  <Icon aria-hidden className="text-brand size-4" /> {KINDS[kind].label}
                </button>
              );
            })}
          </div>
        ))}
      </div>
    </Card>
  );
}

function StepList({ graph, selected, problems, onSelect }: { graph: Graph; selected?: string; problems: Set<string>; onSelect: (id: string) => void }) {
  const name = (id: string) => graph.nodes.find((n) => n.id === id)?.name ?? id;
  return (
    <Card>
      <ol className="divide-line divide-y">
        {inOrder(graph).map((node) => {
          const Icon = ICONS[node.type];
          const lines = graph.edges.filter((e) => e.source === node.id);
          return (
            <li key={node.id}>
              <button type="button" aria-pressed={node.id === selected} onClick={() => onSelect(node.id)} className="hover:bg-sunken aria-pressed:bg-brand-soft flex min-h-14 w-full items-center gap-3 px-4 py-3 text-left text-sm">
                <Icon aria-hidden className="text-brand size-5 shrink-0" />
                <span className="min-w-0">
                  <span className="block font-medium wrap-break-word">{node.name}{problems.has(node.id) && <span className="text-bad"> (not finished)</span>}</span>
                  <span className="text-muted block wrap-break-word">
                    {node.type === "end" ? "The end" : lines.length === 0 ? "Goes nowhere yet" : lines.map((e) => `${e.port === "next" ? "then" : `${PORT_NAMES[e.port]}:`} ${name(e.target)}`).join(" · ")}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
      {graph.nodes.length === 0 && <EmptyState title="No steps yet">Add a start first.</EmptyState>}
    </Card>
  );
}
