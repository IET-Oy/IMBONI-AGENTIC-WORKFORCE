# Plan: Prompt 3, AI intelligence and execution engine

Source: `docs/prompts/03-ai-execution-engine.md`. Design: the "Execution engine" and "Tool gateway" sections of the foundation design.

## Reused
Restricted database roles and RLS, `WorkspaceContext`, the audit log, tasks, messages, approvals, documents, AI employee limits, plan limits, and `ai_requests`, which now records every model call.

## New parts
| Part | Where | What it does |
|---|---|---|
| Provider layer | `imboni/ai` | One interface; adapters for Anthropic, OpenAI and Google; a model list with capabilities and list prices |
| Intelligence | `imboni/modules/intelligence` | Encrypted company keys, company policy, budgets, routing, reserve and settle, usage |
| Execution | `imboni/modules/execution` | Runs, trace, tool registry, gateway, memory, LangGraph runner, checkpoints |
| Engine process | `imboni/engine.py` | Claims runs, renews leases, recovers after a crash, reads documents |
| Notifications | `imboni/modules/notifications` | Tells the requester what happened |

## Decisions
1. **The engine acts as the person who asked.** Every transaction reloads that person's membership and role, under the API's own restricted role. If they lose access, the run stops.
2. **The queue is a table.** A run is saved in the same transaction as its task change. This replaces the proposed Procrastinate: one claim function is enough, and there is no second schema to secure.
3. **LangGraph runs the steps.** Its checkpoints go to our own table, with `tenant_id` and RLS, and are deleted when a run succeeds.
4. **Actions inside the product happen exactly once**: the effect and its record commit together. No tool reaches outside the company yet; the first one that does will need its own record of an unknown outcome.
5. **Ways of working:** advisory reads only; assisted also prepares drafts; approved autonomous asks before each action; controlled autonomous acts, and asks for the categories the company chose. A plan written by a model never authorises anything.
6. **An approval is bound** to a hash of the tool, its version, the exact arguments, the AI employee and its profile version. It works once and expires after 72 hours.
7. **Document access is explicit:** an AI employee can search a document only if it is linked to it, linked to its department, or shared with all AI employees.
8. **Notes an AI employee writes for its own future work wait for a person**, so one misleading document can't change how it behaves later.
9. **A delegated run** never has more autonomy than its parent, can only use acting tools its parent also has, and shares the parent's budget. Depth is limited to 2 and loops are refused.

## Not in this module
Meaning-based (vector) search, tools that reach outside services, and AI-generated pictures. The app labels them as unavailable.
