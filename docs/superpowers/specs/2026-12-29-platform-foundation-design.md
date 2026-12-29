# Platform foundation: design

**Status:** proposed, awaiting product owner approval. Nothing here is built.
**Source:** `docs/master-instructions.md`. Items marked *(proposal)* are not in the master instructions.

## Intent

A foundation on which companies run supervised AI employees, and which later module prompts can extend without rework. IET uses it as an ordinary customer and sells it to others.

**Goals:** proven tenant isolation; one engine through which every agent runs; approvals that cannot be bypassed; every execution costed and logged; agents and departments editable as data.

**Non-goals for the foundation:** department-specific features, a visual workflow builder, and any third-party integration that has no credentials yet.

**It has failed if:** one company can see another's data, an agent can act without the authority it needs, or a screen shows invented figures as real.

## Approaches

The master instructions fix the main stack. The open choice is how the backend is divided.

| Option | Trade-off |
|---|---|
| **A. Modular monolith: one codebase, run as an API process and a worker process (recommended)** | One schema, one set of permission checks, simple to test and host. Module boundaries need automated checks. |
| B. A service per department or function | Independent scaling, but permissions, transactions and tenant context must be repeated across services. Too heavy at this stage. |
| C. n8n as the core engine, with a thin API | Quick automations, but approvals, isolation and cost limits would sit outside our control, and licensing is a problem (see Risks). |

A can later be split along its module boundaries if load requires it.

## Structure

```
apps/web          Next.js: customer app
apps/admin        Next.js: IET platform administration, separate deployment and access
services/backend  FastAPI API + worker, one Python package
  modules/        identity, tenancy, workforce, knowledge, tasks, engine,
                  governance, workflows, reporting, notifications, billing, platform_admin
packages/ui       shared design system
packages/api      TypeScript client generated from the backend's OpenAPI schema
supabase/         migrations, storage policies, local configuration
```

Modules call each other through public service interfaces, not each other's tables. CI checks this.

## Key decisions

### Tenant isolation

- The browser uses Supabase only to sign in. Business data goes through FastAPI, so there is one place for permission checks.
- **FastAPI must not use Supabase's service-role key or an owner role for tenant requests, because those bypass RLS.** It connects as a restricted role without `BYPASSRLS` and sets the verified user and tenant for each transaction with `SET LOCAL`. No context means no rows.
- Tables use `FORCE ROW LEVEL SECURITY`. Foreign keys between tenant tables include `tenant_id`, so records cannot link across companies.
- Workers, vector search, file paths, caches and orchestration checkpoints carry the same tenant context.
- An automated test finds every tenant table and fails if RLS or isolation coverage is missing.
- A user may belong to several companies. The active company is chosen explicitly and checked against membership on each request.

### Platform administration

A separate app and separate staff roles. IET staff have no default access to customer content. Support access is time-limited, has a stated reason, and appears in the customer's audit log *(proposal)*. IET Oy's own workspace is a normal tenant.

### Agents and departments

- Templates are versioned platform data. Creating a workspace copies them, so later template changes never overwrite a company's edits.
- An agent has an immutable UUID. Name, title, portrait and biography are ordinary editable fields.
- Behavioural configuration is versioned. Each execution records the version it used, so history stays explainable *(proposal)*.
- Hashtags live in an alias table, unique per tenant and case-insensitive. Retired hashtags stay reserved, so old mentions still resolve to the right agent *(proposal)*.
- "Replace" creates a new agent and reassigns open work. It never rewrites history.

### Execution engine

- LangGraph runs the steps inside a task. **Our own tables remain the record** for tasks, approvals and costs, so the engine can be changed without losing history.
- Jobs queue in PostgreSQL *(proposal: Procrastinate)*, avoiding a second data store. A task and its job are saved in the same transaction.
- A job may run more than once after a crash. Every external action therefore has an idempotency key, and an action with an unknown outcome goes to a person rather than being retried blindly.
- Provider adapters share one interface that declares capabilities, because settings such as temperature are not supported by every model.
- Budget is reserved before a model call and settled afterwards, so parallel tasks cannot overspend.
- Fallback uses only providers the company has allowed, since switching provider changes where data goes.
- Delegation has depth, loop and budget limits. A delegated agent never gains more authority than the task that called it.

### Tool gateway and approvals

Every action takes one path:

`agent proposes → schema check → permission and policy → approval if needed → recheck → execute → audit`

- An approval is bound to a hash of the exact action, its parameters, target, agent and policy version. It is single-use and expires. Any change invalidates it.
- The proposing agent can never approve. Approvers are people with the right role; high-risk actions can require two *(proposal)*.
- Risk is assigned to tools in code and policy, not judged by a model. A company may tighten the platform minimum but not lower it.

| Mode | What an agent may do |
|---|---|
| Advisory | Analyse and recommend only |
| Assisted | Prepare actions; a person approves each one |
| Approved autonomous | Carry out an approved plan, within its exact scope |
| Controlled autonomous | Act alone within set limits; sensitive actions still need approval |

- Documents, emails and web pages are untrusted input. Text in them cannot grant authority, because authority is never read from text.
- Stop controls exist per agent, per company and platform-wide *(proposal)*.
- CYRA's tools check the target against the company's authorised assets, with verified ownership, on every run.

### Secrets, audit and data labels

- Integration credentials are encrypted per tenant, decrypted only in the tool gateway, and never placed in prompts or logs.
- The audit log is append-only for application roles.
- Figures shown to users carry a source label (verified, estimated, simulated or sample) and a timestamp.

### Billing

Plans and entitlements are data. One entitlement service enforces all limits. Usage is an append-only ledger. The payment provider sits behind an adapter; until credentials exist, checkout says "awaiting credentials" and no payment is simulated.

## Risks for the product owner

1. **n8n licensing.** n8n's Sustainable Use License allows use "only for your own internal business purposes" or non-commercial use. Offering it inside a paid product probably needs a commercial agreement with n8n. Plan: run customer workflows on our own engine, connect to a customer's *own* n8n by webhook, and embed n8n only after IET has written permission.
2. **EU AI Act and GDPR.** AI used for recruitment or evaluating staff can count as high-risk, and people may need to be told they are dealing with AI. Plan: host data in the EU, mark AI-generated communication, keep HR agents advisory by default, and support export, deletion and retention. IET should confirm obligations and current dates with legal counsel.
3. **Provider data terms.** Customers need to know which AI providers process their data. Plan: each company chooses its allowed providers.

## Build order

Each stage ends working, tested and documented.

| Stage | Result |
|---|---|
| 1. Secure workspace | Sign-up, company creation, invitations, roles, tenant isolation, audit log, responsive app shell, CI |
| 2. Workforce | Departments, editable agents, templates, hashtags, portraits, reporting lines |
| 3. Engine | Provider adapters, durable tasks, cost limits, execution logs, conversations |
| 4. Governance | Tool gateway, four modes, approvals, notifications, stop controls |
| 5. Knowledge | Documents, retrieval, scoped memory |
| 6. Collaboration | Chief of Staff, delegation, schedules, workflows |
| 7. Insight | Dashboards, KPIs, reports |
| 8. Commercial | Plans, trials, metering, invoices, platform administration app |

Usage recording begins in stage 3 and entitlement checks in stage 1, so billing is not retrofitted. No agent gets a tool with external effects before stage 4.

If a later module prompt implies another order, this table is revised rather than worked around.

## Testing

- Isolation and permission tests run against real PostgreSQL with RLS, never a mock.
- AI provider calls use recorded or stubbed responses in CI, labelled as such. Live checks run only when credentials are present.
- Browser tests cover the main journeys at desktop, tablet and mobile sizes, including accessibility checks.

## Needed from the product owner

| Item | Needed by |
|---|---|
| Names of the 16 departments and default agent profiles | Stage 2 |
| Supabase project in an EU region | First deployment; stage 1 can be built and tested locally |
| API key for at least one AI provider | Stage 3 live execution |
| Backend container host | First deployment |
| Payment provider choice | Stage 8 |

## Left to the builder

Library choices within the stack, table details, component structure and visual design within an agreed design system.
