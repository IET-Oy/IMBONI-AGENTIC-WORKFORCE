"use client";
import {
  Background, Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, useReactFlow,
  type Edge, type Node, type NodeProps, type OnEdgesChange, type OnNodesChange,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  Bell, Bot, CalendarClock, CircleCheck, CircleStop, Clock, GitBranch, ListTodo, Pause, Play, Send, ShieldCheck, SquareFunction, TriangleAlert, Users, X, Zap,
  type LucideIcon,
} from "lucide-react";
import { useMemo, useState } from "react";
import type { Graph, GraphNode, WorkflowStep } from "@/lib/api/client";
import { canConnect, connect, KINDS, PORT_NAMES, portsOf, STEP_LOOK, STEP_WIDTH, TRIGGERS, type Kind, type Port } from "@/lib/workflow";

export const ICONS: Record<Kind, LucideIcon> = {
  start: Play, schedule: CalendarClock, event: Zap, ai_agent: Bot, delegate: Users, task: ListTodo, integration: Send, transform: SquareFunction,
  notification: Bell, condition: GitBranch, approval: ShieldCheck, delay: Clock, end: CircleStop,
};
/** What a dragged step from the list carries. */
export const DRAG_TYPE = "application/x-imboni-step";

type Data = { step: GraphNode; problem: boolean; status?: WorkflowStep["status"]; editable: boolean };
type FlowNode = Node<Data, "step">;

const MARKS: Partial<Record<WorkflowStep["status"], { icon: LucideIcon; style: string }>> = {
  succeeded: { icon: CircleCheck, style: "text-brand" }, failed: { icon: X, style: "text-bad" },
  waiting: { icon: Clock, style: "text-warn" }, sending: { icon: Send, style: "text-warn" }, cancelled: { icon: Pause, style: "text-muted" },
};

function StepNode({ data: { step, problem, status, editable }, selected }: NodeProps<FlowNode>) {
  const Icon = ICONS[step.type];
  const mark = status && MARKS[status];
  const ports = portsOf(step.type);
  const border = status === "failed" || problem ? "border-bad" : selected ? "border-brand" : "border-control";
  const dot = "bg-(--float)! border-brand! size-3.5! border-2!";
  return (
    <div
      style={{ width: STEP_WIDTH }}
      className={`bg-(--float) rounded-xl border-2 px-3 py-2.5 text-left text-sm shadow-sm ${border} ${selected ? "outline-brand outline-2 outline-offset-2" : ""} ${status === "skipped" || status === "pending" ? "border-dashed" : ""}`}
    >
      {!TRIGGERS.includes(step.type) && <Handle type="target" position={Position.Top} className={dot} isConnectable={editable} />}
      <div className="flex items-center gap-2.5">
        <span className="bg-brand-soft text-brand grid size-8 shrink-0 place-items-center rounded-lg"><Icon aria-hidden className="size-4" /></span>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-semibold">{step.name}</span>
          {(status || step.name !== KINDS[step.type].label) && <span className="text-muted block truncate text-xs">{status ? STEP_LOOK[status].label : KINDS[step.type].label}</span>}
        </span>
        {mark && <mark.icon aria-hidden className={`size-5 shrink-0 ${mark.style}`} />}
        {problem && <TriangleAlert aria-label="Not finished" className="text-bad size-4 shrink-0" />}
      </div>
      {ports.length > 1 && (
        <div className="text-muted mt-2 flex justify-around text-xs">{ports.map((port) => <span key={port}>{PORT_NAMES[port]}</span>)}</div>
      )}
      {ports.map((port, index) => (
        <Handle key={port} id={port} type="source" position={Position.Bottom} className={dot} isConnectable={editable} style={{ left: `${((index + 0.5) / ports.length) * 100}%` }} />
      ))}
    </div>
  );
}
const NODE_TYPES = { step: StepNode };
const edgeId = (e: Graph["edges"][number]) => `${e.source}:${e.port}:${e.target}`;

type Props = {
  graph: Graph;
  selected?: string;
  onSelect: (id: string | undefined) => void;
  problems?: Set<string>;
  statuses?: Map<string, WorkflowStep>;
  /** Left out: only for looking. `moving` is true while a step is being dragged. */
  onChange?: (graph: Graph, moving: boolean) => void;
  onDropStep?: (kind: Kind, at: { x: number; y: number }) => void;
};

function Canvas({ graph, selected, onSelect, problems, statuses, onChange, onDropStep }: Props) {
  const flow = useReactFlow();
  // The library measures each step itself. The graph stays the only source for everything else.
  const [measured, setMeasured] = useState<Record<string, FlowNode["measured"]>>({});
  const [line, setLine] = useState<string>();
  const editable = !!onChange;
  const nodes = useMemo<FlowNode[]>(() => graph.nodes.map((step) => ({
    id: step.id, type: "step", position: { x: step.x, y: step.y }, measured: measured[step.id], selected: step.id === selected,
    ariaLabel: `${step.name}, ${KINDS[step.type].label}${statuses?.get(step.id) ? `, ${STEP_LOOK[statuses.get(step.id)!.status].label}` : ""}`,
    data: { step, problem: problems?.has(step.id) ?? false, status: statuses?.get(step.id)?.status, editable },
  })), [graph.nodes, measured, selected, problems, statuses, editable]);
  const edges = useMemo<Edge[]>(() => graph.edges.map((edge) => {
    const from = statuses?.get(edge.source);
    const taken = from?.status === "succeeded" && from.port === edge.port;
    return {
      id: edgeId(edge), source: edge.source, sourceHandle: edge.port, target: edge.target, selected: edgeId(edge) === line,
      type: "smoothstep", markerEnd: { type: MarkerType.ArrowClosed, color: "var(--control)" },
      style: { stroke: taken || edgeId(edge) === line ? "var(--brand)" : "var(--control)", strokeWidth: taken || edgeId(edge) === line ? 3 : 1.5 },
    };
  }), [graph.edges, statuses, line]);

  const changeNodes: OnNodesChange<FlowNode> = (changes) => {
    const next = changes.applyTo(nodes);
    const known = new Map(next.map((n) => [n.id, n]));
    setMeasured((old) => {
      const changed = next.some((n) => n.measured?.width !== old[n.id]?.width || n.measured?.height !== old[n.id]?.height);
      return changed ? Object.fromEntries(next.map((n) => [n.id, n.measured])) : old;
    });
    const chosen = next.find((n) => n.selected && n.id !== selected);
    if (chosen) { onSelect(chosen.id); setLine(undefined); }
    if (!onChange) return;
    const moved = graph.nodes.some((n) => { const now = known.get(n.id); return now && (now.position.x !== n.x || now.position.y !== n.y); });
    const gone = graph.nodes.filter((n) => !known.has(n.id)).map((n) => n.id);
    if (gone.length) onSelect(undefined);
    if (moved || gone.length) {
      onChange({
        nodes: graph.nodes.filter((n) => known.has(n.id)).map((n) => ({ ...n, x: Math.round(known.get(n.id)!.position.x), y: Math.round(known.get(n.id)!.position.y) })),
        edges: graph.edges.filter((e) => !gone.includes(e.source) && !gone.includes(e.target)),
      }, !gone.length && next.some((n) => n.dragging));
    }
  };
  const changeEdges: OnEdgesChange = (changes) => {
    const next = changes.applyTo(edges);
    const chosen = next.find((e) => e.selected && e.id !== line);
    if (chosen) { setLine(chosen.id); onSelect(undefined); }
    if (onChange && next.length < edges.length) {
      const left = new Set(next.map((e) => e.id));
      onChange({ ...graph, edges: graph.edges.filter((e) => left.has(edgeId(e))) }, false);
      setLine(undefined);
    }
  };
  return (
    <ReactFlow
      nodes={nodes} edges={edges} nodeTypes={NODE_TYPES} onNodesChange={changeNodes} onEdgesChange={changeEdges}
      nodesDraggable={editable} nodesConnectable={editable} edgesFocusable={editable} deleteKeyCode={editable ? ["Backspace", "Delete"] : null}
      onConnect={({ source, target, sourceHandle }) => onChange?.(connect(graph, { source, target, port: (sourceHandle ?? "next") as Port }), false)}
      isValidConnection={({ source, target }) => canConnect(graph, source, target)}
      onPaneClick={() => { onSelect(undefined); setLine(undefined); }}
      onDragOver={(event) => { if (editable) { event.preventDefault(); event.dataTransfer.dropEffect = "move"; } }}
      onDrop={(event) => {
        const kind = event.dataTransfer.getData(DRAG_TYPE) as Kind;
        if (!editable || !(kind in KINDS)) return;
        event.preventDefault();
        const at = flow.screenToFlowPosition({ x: event.clientX, y: event.clientY });
        onDropStep?.(kind, { x: Math.round(at.x - STEP_WIDTH / 2), y: Math.round(at.y - 26) });
      }}
      fitView fitViewOptions={{ maxZoom: 1, padding: "32px" }} minZoom={0.2} maxZoom={1.5} connectionRadius={36} zoomOnScroll={false} preventScrolling={false}
      ariaLabelConfig={{ "node.a11yDescription.default": "Press Enter to open its settings. Use the arrow keys to move it and Delete to remove it." }}
      aria-label="Workflow drawing"
    >
      <Background color="var(--line)" gap={20} />
      <Controls showInteractive={false} position="bottom-right" />
    </ReactFlow>
  );
}

/** The drawing of a workflow. Everything it can do is also possible in the list of steps. */
export const WorkflowCanvas = ({ className = "h-[60vh] min-h-96", ...props }: Props & { className?: string }) => (
  <div className={`border-line bg-surface workflow-canvas overflow-hidden rounded-xl border ${className}`}>
    <ReactFlowProvider><Canvas {...props} /></ReactFlowProvider>
  </div>
);
