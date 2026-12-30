import type { Graph, GraphEdge, GraphNode, WorkflowRun, WorkflowStep } from "./api/client";

export type Kind = GraphNode["type"];
export type Port = GraphEdge["port"];
type NodeOf<K extends Kind> = Extract<GraphNode, { type: K }>;

export const KINDS: Record<Kind, { label: string; group: "Start" | "Do" | "Decide" | "Finish"; help: string }> = {
  start: { label: "Start", group: "Start", help: "A person starts it" },
  schedule: { label: "Schedule", group: "Start", help: "Starts at set times" },
  event: { label: "Event", group: "Start", help: "Starts when something happens in Imboni" },
  ai_agent: { label: "AI employee", group: "Do", help: "An AI employee does a piece of work" },
  delegate: { label: "Delegation", group: "Do", help: "One AI employee passes work to a colleague" },
  task: { label: "Task", group: "Do", help: "Creates a task for a person" },
  integration: { label: "Send outside", group: "Do", help: "Sends values to a connected address" },
  transform: { label: "Change values", group: "Do", help: "Writes texts and calculates" },
  notification: { label: "Notification", group: "Do", help: "Tells someone in Imboni" },
  condition: { label: "Condition", group: "Decide", help: "Goes one way or the other" },
  approval: { label: "Approval", group: "Decide", help: "A person says yes or no" },
  delay: { label: "Delay", group: "Decide", help: "Waits before it goes on" },
  end: { label: "End", group: "Finish", help: "This way is finished" },
};
export const TRIGGERS: Kind[] = ["start", "schedule", "event"];
export const PORT_NAMES: Record<Port, string> = { next: "Next", yes: "Yes", no: "No", approved: "Approved", rejected: "Not approved" };

export const portsOf = (kind: Kind): Port[] =>
  kind === "condition" ? ["yes", "no"] : kind === "approval" ? ["approved", "rejected"] : kind === "end" ? [] : ["next"];

/** What later steps can use from a step. The server checks it again and has the last word. */
const TASK = { title: "Task title", description: "Task description", priority: "Priority", due_on: "Due date", department: "Department", assignee: "Assigned to", id: "Task ID" };
const ABOUT: Record<string, Record<string, string>> = {
  task: TASK, document: { name: "File name", id: "Document ID" }, approval: { title: "Request", decision: "Decision", note: "Note", id: "Request ID" },
};
export function outputsOf(node: GraphNode): Record<string, string> {
  switch (node.type) {
    case "start": return Object.fromEntries(node.fields.map((f) => [f.key, f.label]));
    case "schedule": return { date: "Date", time: "Time" };
    case "event": return node.event ? ABOUT[node.event.split(".")[0]!]! : {};
    case "ai_agent": case "delegate": return { summary: "Summary", answer: "Full answer" };
    case "task": return { title: "Task title", status: "Task status", id: "Task ID" };
    case "integration": return { response: "Response", status: "Response code" };
    case "approval": return { decision: "Decision", note: "Note", decided_by: "Decided by" };
    case "transform": return Object.fromEntries(node.steps.map((s) => [s.key, s.key]));
    default: return {};
  }
}

const EMPTY: { [K in Kind]: () => Omit<NodeOf<K>, "id" | "name" | "x" | "y" | "type"> } = {
  start: () => ({ fields: [] }),
  schedule: () => ({ every: "day", at: "09:00", weekdays: [], day_of_month: 1, working_days_only: true }),
  event: () => ({ event: null }),
  ai_agent: () => ({ agent_id: null, instruction: "", due_in_days: null }),
  delegate: () => ({ from_agent_id: null, agent_id: null, instruction: "", deliverable: "", due_in_days: null }),
  task: () => ({ title: "", description: "", assignee_member_id: null, assignee_agent_id: null, department_id: null, project_id: null, priority: "normal", due_in_days: null, requires_approval: false, wait: true }),
  integration: () => ({ connection_id: null, payload: [] }),
  transform: () => ({ steps: [] }),
  notification: () => ({ to: "requester", member_id: null, department_id: null, message: "" }),
  condition: () => ({ match: "all", rules: [{ value: "", operator: "equals", compare: "" }] }),
  approval: () => ({ title: "", details: "", action_type: "other", department_id: null, someone_else: false, wait_hours: null }),
  delay: () => ({ amount: 1, unit: "hours" }),
  end: () => ({ outcome: "success", message: "" }),
};

export const STEP_WIDTH = 220;
const COLUMN = 280;
const ROW = 130;

/** Adds a step. After a chosen step it is connected to it, or put into the line that already leaves it. */
export function addStep(graph: Graph, kind: Kind, { after, at }: { after?: string; at?: { x: number; y: number } } = {}): { graph: Graph; id: string } {
  let number = 1;
  const taken = new Set(graph.nodes.map((n) => n.id));
  const names = new Set(graph.nodes.map((n) => n.name));
  while (taken.has(`${kind}_${number}`)) number += 1;
  const id = `${kind}_${number}`;
  const { label } = KINDS[kind];
  let name = label;
  for (let n = 2; names.has(name); n += 1) name = `${label} ${n}`;

  const source = TRIGGERS.includes(kind) ? undefined : graph.nodes.find((n) => n.id === after);
  const leaving = (port: Port) => graph.edges.filter((e) => e.source === source?.id && e.port === port);
  const ports = source ? portsOf(source.type) : [];
  const free = ports.find((port) => !leaving(port).length);
  const way = portsOf(kind)[0];
  const line = !free && way ? ports.flatMap(leaving)[0] : undefined;
  let { nodes, edges } = graph;
  const lowest = nodes.length ? Math.max(...nodes.map((n) => n.y)) + ROW : 0;
  let place = at ?? (source ? { x: source.x + (free && free !== ports[0] ? COLUMN : 0), y: source.y + ROW } : { x: 0, y: lowest });
  if (source && free) edges = [...edges, { source: source.id, port: free, target: id }];
  if (source && line && way) {
    const later = new Set([line.target, ...nodes.filter((n) => stepsBefore(graph, n.id).has(line.target)).map((n) => n.id)]);
    if (nodes.some((n) => later.has(n.id) && n.y < place.y + ROW)) nodes = nodes.map((n) => (later.has(n.id) ? { ...n, y: n.y + ROW } : n));
    edges = [...edges.filter((e) => e !== line), { source: source.id, port: line.port, target: id }, { source: id, port: way, target: line.target }];
  }
  while (!at && nodes.some((n) => Math.abs(n.x - place.x) < STEP_WIDTH && Math.abs(n.y - place.y) < ROW - 30)) place = { x: place.x, y: place.y + ROW };
  const node = { id, name, type: kind, ...place, ...EMPTY[kind]() } as GraphNode;
  return { id, graph: { nodes: [...nodes, node], edges } };
}

export const removeSteps = (graph: Graph, ids: string[]): Graph => ({
  nodes: graph.nodes.filter((n) => !ids.includes(n.id)),
  edges: graph.edges.filter((e) => !ids.includes(e.source) && !ids.includes(e.target)),
});

/** Every step that comes before this one. */
export function stepsBefore(graph: Graph, id: string): Set<string> {
  const found = new Set<string>();
  const look = [id];
  for (let next = look.pop(); next; next = look.pop()) {
    for (const edge of graph.edges) if (edge.target === next && !found.has(edge.source)) { found.add(edge.source); look.push(edge.source); }
  }
  return found;
}

/** A line may not lead to a trigger or back to a step before it. */
export function canConnect(graph: Graph, source: string, target: string): boolean {
  const to = graph.nodes.find((n) => n.id === target);
  return !!to && source !== target && !TRIGGERS.includes(to.type) && !stepsBefore(graph, source).has(target);
}

export function connect(graph: Graph, edge: GraphEdge): Graph {
  const exists = graph.edges.some((e) => e.source === edge.source && e.port === edge.port && e.target === edge.target);
  return exists || !canConnect(graph, edge.source, edge.target) ? graph : { ...graph, edges: [...graph.edges, edge] };
}

/** Values this step can use, as options for a list. */
export function valuesFor(graph: Graph, id: string, ownSteps = false): { value: string; label: string }[] {
  const before = stepsBefore(graph, id);
  if (ownSteps) before.add(id);
  return [
    ...graph.nodes.filter((n) => before.has(n.id)).flatMap((n) => Object.entries(outputsOf(n)).map(([key, label]) => ({ value: `{{${n.id}.${key}}}`, label: `${n.name}: ${label}` }))),
    { value: "{{run.date}}", label: "This run: Date it started" },
    { value: "{{run.workflow}}", label: "This run: Workflow name" },
    { value: "{{run.id}}", label: "This run: Run ID" },
  ];
}

/** The order in which steps can run: each after everything that leads to it. */
export function inOrder(graph: Graph): GraphNode[] {
  const depth = new Map(graph.nodes.map((n) => [n.id, 0]));
  // One pass for each step is enough. A loop just stops there.
  for (let pass = 0; pass < graph.nodes.length; pass += 1) {
    let moved = false;
    for (const { source, target } of graph.edges) {
      const next = (depth.get(source) ?? 0) + 1;
      if (depth.has(target) && next > depth.get(target)! && next < graph.nodes.length) { depth.set(target, next); moved = true; }
    }
    if (!moved) break;
  }
  return [...graph.nodes].sort((a, b) => depth.get(a.id)! - depth.get(b.id)! || a.x - b.x);
}

/** Puts the steps in tidy rows from top to bottom. A line that passes a row keeps a free place in it. */
export function arrange(graph: Graph): Graph {
  const order = inOrder(graph);
  const depth = new Map<string, number>();
  for (const node of order) {
    const before = graph.edges.filter((e) => e.target === node.id && depth.has(e.source)).map((e) => depth.get(e.source)!);
    depth.set(node.id, before.length ? Math.max(...before) + 1 : 0);
  }
  const rows = new Map<number, (string | undefined)[]>();
  const row = (number: number) => rows.get(number) ?? rows.set(number, []).get(number)!;
  for (const node of order) row(depth.get(node.id)!).push(node.id);
  for (const edge of graph.edges) {
    const from = graph.nodes.find((n) => n.id === edge.source)!;
    const first = portsOf(from.type).length > 1 && edge.port === portsOf(from.type)[0];
    for (let passed = depth.get(edge.source)! + 1; passed < depth.get(edge.target)!; passed += 1) {
      if (first) row(passed).unshift(undefined); else row(passed).push(undefined);
    }
  }
  return {
    ...graph,
    nodes: graph.nodes.map((node) => {
      const places = row(depth.get(node.id)!);
      return { ...node, x: (places.indexOf(node.id) - (places.length - 1) / 2) * COLUMN, y: depth.get(node.id)! * ROW };
    }),
  };
}

type Look = { label: string; tone: "neutral" | "good" | "warn" | "bad" };
export const RUN_LOOK: Record<WorkflowRun["status"], Look> = {
  running: { label: "Running", tone: "good" }, paused: { label: "Paused", tone: "warn" }, succeeded: { label: "Finished", tone: "good" },
  failed: { label: "Failed", tone: "bad" }, cancelled: { label: "Stopped", tone: "neutral" },
};
export const STEP_LOOK: Record<WorkflowStep["status"], Look> = {
  pending: { label: "Not started", tone: "neutral" }, waiting: { label: "In progress", tone: "warn" }, sending: { label: "Sending", tone: "warn" },
  succeeded: { label: "Done", tone: "good" }, failed: { label: "Failed", tone: "bad" }, skipped: { label: "Not needed", tone: "neutral" }, cancelled: { label: "Stopped", tone: "neutral" },
};
export const STARTED_BY: Record<WorkflowRun["started_by"], string> = { person: "by hand", schedule: "by its schedule", event: "by an event", agent: "by an AI employee" };
export const EVENTS = [
  ["task.created", "A task is created"], ["task.completed", "A task is done"], ["task.overdue", "A task becomes overdue"],
  ["document.ready", "A document can be read"], ["approval.decided", "A request is approved or rejected"],
].map(([value, label]) => ({ value: value!, label: label! }));

export function duration(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min`;
  if (seconds < 86_400) return `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min`;
  return `${Math.floor(seconds / 86_400)} d ${Math.floor((seconds % 86_400) / 3600)} h`;
}
