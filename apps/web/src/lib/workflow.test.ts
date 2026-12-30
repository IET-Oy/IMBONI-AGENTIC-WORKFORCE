import { describe as group, expect, test } from "vitest";
import type { Graph } from "./api/client";
import { addStep, arrange, canConnect, connect, duration, inOrder, KINDS, outputsOf, removeSteps, valuesFor, type Kind } from "./workflow";

/** What the server creates a new workflow with. */
const FIRST_GRAPH = (): Graph => {
  const start = addStep({ nodes: [], edges: [] }, "start");
  return addStep(start.graph, "end", { after: start.id }).graph;
};
const lines = (graph: Graph) => graph.edges.map((e) => `${e.source}-${e.port}-${e.target}`).sort();
const places = (graph: Graph) => new Set(graph.nodes.map((n) => `${n.x},${n.y}`));

group("adding a step", () => {
  test("a new workflow goes from its start to its end", () => {
    expect(lines(FIRST_GRAPH())).toEqual(["start_1-next-end_1"]);
  });
  test("after a chosen step it goes into the line that leaves it, and later steps make room", () => {
    const { graph, id } = addStep(FIRST_GRAPH(), "approval", { after: "start_1" });
    expect(id).toBe("approval_1");
    expect(lines(graph)).toEqual(["approval_1-approved-end_1", "start_1-next-approval_1"]);
    expect(places(graph).size).toBe(3);
  });
  test("a free way out is used first", () => {
    const { graph } = addStep(addStep(FIRST_GRAPH(), "condition", { after: "start_1" }).graph, "notification", { after: "condition_1" });
    expect(lines(graph)).toContain("condition_1-no-notification_1");
    expect(lines(graph)).toContain("condition_1-yes-end_1");
  });
  test("an end or a trigger never breaks a line", () => {
    for (const kind of ["end", "schedule"] as Kind[]) {
      expect(lines(addStep(FIRST_GRAPH(), kind, { after: "start_1" }).graph)).toEqual(["start_1-next-end_1"]);
    }
  });
  test("where it was dropped is where it stays, unconnected", () => {
    const { graph, id } = addStep(FIRST_GRAPH(), "delay", { at: { x: 400, y: 20 } });
    expect(graph.nodes.find((n) => n.id === id)).toMatchObject({ x: 400, y: 20 });
    expect(graph.edges).toHaveLength(1);
  });
  test("ids and names stay unique, also after one was removed", () => {
    let graph = FIRST_GRAPH();
    for (let i = 0; i < 3; i += 1) graph = addStep(graph, "delay").graph;
    graph = addStep(removeSteps(graph, ["delay_2"]), "delay").graph;
    expect(new Set(graph.nodes.map((n) => n.id)).size).toBe(graph.nodes.length);
    expect(new Set(graph.nodes.map((n) => n.name)).size).toBe(graph.nodes.length);
  });
  test("every kind can be added", () => {
    for (const kind of Object.keys(KINDS) as Kind[]) expect(addStep({ nodes: [], edges: [] }, kind).graph.nodes[0]!.type).toBe(kind);
  });
});

group("connecting", () => {
  const graph = addStep(addStep(FIRST_GRAPH(), "delay", { after: "start_1" }).graph, "task", { after: "delay_1" }).graph;
  test("no loops, no line to itself and none into a trigger", () => {
    expect(canConnect(graph, "task_1", "delay_1")).toBe(false);
    expect(canConnect(graph, "delay_1", "delay_1")).toBe(false);
    expect(canConnect(graph, "delay_1", "start_1")).toBe(false);
    expect(canConnect(graph, "start_1", "task_1")).toBe(true);
  });
  test("the same line isn't added twice", () => {
    expect(connect(graph, { source: "start_1", port: "next", target: "delay_1" })).toBe(graph);
  });
  test("removing a step takes its lines with it", () => {
    expect(lines(removeSteps(graph, ["delay_1"]))).toEqual(["task_1-next-end_1"]);
  });
});

group("values", () => {
  test("only steps before it offer values", () => {
    let graph = addStep(FIRST_GRAPH(), "ai_agent", { after: "start_1" }).graph;
    graph = addStep(graph, "notification", { after: "ai_agent_1" }).graph;
    const options = valuesFor(graph, "notification_1").map((o) => o.value);
    expect(options).toContain("{{ai_agent_1.summary}}");
    expect(options).toContain("{{run.date}}");
    expect(valuesFor(graph, "ai_agent_1").map((o) => o.value)).not.toContain("{{ai_agent_1.summary}}");
  });
  test("a start offers what the person filled in", () => {
    const [start] = FIRST_GRAPH().nodes;
    expect(outputsOf({ ...start!, fields: [{ key: "customer", label: "Customer", required: true }] } as never)).toEqual({ customer: "Customer" });
  });
});

group("order", () => {
  test("each step comes after everything that leads to it, and tidy steps don't overlap", () => {
    let graph = addStep(FIRST_GRAPH(), "condition", { after: "start_1" }).graph;
    graph = addStep(graph, "delay", { after: "condition_1" }).graph;
    graph = connect(graph, { source: "delay_1", port: "next", target: "end_1" });
    expect(inOrder(graph).map((n) => n.id)).toEqual(["start_1", "condition_1", "delay_1", "end_1"]);
    expect(places(arrange(graph)).size).toBe(4);
  });
  test("a line past a step doesn't run behind it", () => {
    const graph = connect(addStep(addStep(FIRST_GRAPH(), "approval", { after: "start_1" }).graph, "delay", { after: "start_1" }).graph, { source: "start_1", port: "next", target: "end_1" });
    const x = (id: string) => arrange(graph).nodes.find((n) => n.id === id)!.x;
    expect(x("end_1")).toBe(0);
    expect(x("delay_1")).toBeLessThan(0);
  });
  test("a loop in old data doesn't hang", () => {
    const [a, b] = FIRST_GRAPH().nodes;
    expect(inOrder({ nodes: [a!, b!], edges: [{ source: a!.id, port: "next", target: b!.id }, { source: b!.id, port: "next", target: a!.id }] })).toHaveLength(2);
  });
});

test.each([[5, "5 s"], [125, "2 min"], [7_500, "2 h 5 min"], [183_600, "2 d 3 h"]])("%i seconds is %s", (seconds, text) => {
  expect(duration(seconds)).toBe(text);
});
