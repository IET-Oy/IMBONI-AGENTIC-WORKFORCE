# What works today

Updated 2026-12-30, after Prompt 5 (tasks and workflow automation).

## Company app

| Feature | Status |
|---|---|
| Sign-up with email confirmation, sign-in, password reset | Implemented |
| Company creation, several companies per person, company profile and settings | Implemented |
| Tenant isolation in the API and the database | Implemented |
| Six default roles, custom roles, department-limited roles | Implemented |
| Invitations | Implemented by shareable link. Sending them by email is **unavailable** (not built) |
| Closing an account, leaving or deactivating a company | Implemented |
| Departments: 16 defaults, editing, reorganising, archiving, objectives, KPIs, procedures, knowledge, limits | Implemented |
| AI employee directory, profiles, ten-step wizard, 18 default templates, private templates, duplicating, restoring | Implemented |
| Change history of AI employees, with restore | Implemented |
| Pictures: upload, crop, replace, remove | Implemented |
| Generating pictures with AI | **Unavailable**: no image provider is connected |
| AI writing help and test conversations | **Awaiting credentials** (see AI engine) |
| KPI targets | Recorded. Progress **isn't measured** |
| Tasks and workflows | Implemented, see below |
| Messages in channels | Implemented, between people. AI employees can post as part of their work, but don't answer in chat. The page checks for new ones every five seconds |
| Documents | Implemented: upload, download, delete, up to 20 MB each. People search by file name. AI employees search the text of files they are given |
| Approvals | Implemented. An approved action of an AI employee is carried out once, exactly as shown. A request made by a person is only a recorded decision |
| Reports | Implemented: one kind, company activity, created on request |
| Dashboard and audit log | Implemented, from live records |
| Integrations | The three AI providers, and outgoing connections that send values to an https address, such as an n8n webhook. All others, including a built-in n8n, are **unavailable** and listed as planned |
| Plan limits for people, AI employees and storage | Implemented and enforced by the server. The numbers are provisional |

## AI engine

**No real AI service has been used yet.** Everything below was tested against a local stand-in that copies the three providers' formats. Without a provider key the app says "awaiting credentials"; with the stand-in it says "simulated".

| Feature | Status |
|---|---|
| Anthropic, OpenAI and Google Gemini adapters | Built, **awaiting credentials**. The OpenAI and Gemini adapters follow their published SDKs |
| Company keys: encrypted, checked, replaced, removed | Implemented. A key never returns to the browser |
| Choosing a model by profile, difficulty, needs, cost, plan and health, with fallback | Implemented |
| Running tasks: plan, steps, checks, result, cost | Implemented |
| Recovery after a crash, retries, time limits, stopping, asking a person | Implemented |
| Delegating to another AI employee, asking a teammate | Implemented, two levels deep |
| Tools inside Imboni: search documents, read and create tasks, post messages, draft reports and emails, ask a person, delegate, take notes, start a workflow | Implemented |
| Tools that reach outside: email sending, calendars, web, CRM, accounts | **Unavailable** |
| Memory: task, AI employee, department and company, plus the run's own conversation | Implemented. A note for future work waits for a person |
| Reading documents | Text, CSV, PDF and Word where the file holds text. Search is by words, **not by meaning** |
| Budgets for a run, AI employee, department, company and plan | Implemented and checked before each request |
| Costs | **Estimates** from published list prices, not invoices |
| Traces, request log, provider health, notifications | Implemented |

## Tasks and workflows

Tested end to end, including two AI employees, an approval, a pause, a crash and a failed step. AI answers and outside systems were stand-ins, so **no message has gone to a real outside system yet**.

| Feature | Status |
|---|---|
| Tasks for people and AI employees: projects, priority, dates, subtasks, waiting for other tasks, files, results, comments with replies, progress, history | Implemented |
| Approval of a finished task by someone else | Implemented |
| Overdue tasks: the owner is told, later the manager | Implemented, inside the app. No emails |
| Workflow builder: 13 kinds of steps, drag and drop, keyboard, and a list view for touch and screen readers | Implemented |
| Checking, versions, activating, switching off | Implemented |
| Starting by hand, on a schedule, by an event in Imboni, or by an AI employee | Implemented |
| Running: checkpoints, automatic repeats, pause, stop, try again, time and cost limits | Implemented |
| Dashboard, runs, steps, costs, log | Implemented. AI costs are estimates |
| Sending to outside addresses | Built, **not tried with a real system** |
| Incoming webhooks, email and calendar steps, repeating steps for each item of a list | **Unavailable** |

## Chief of Staff

Tested end to end with eight departments, but only against the stand-in. How well a real model plans and spots contradictions is **not known yet**.

| Feature | Status |
|---|---|
| Conversation, requests with a deadline, files, spending limit and usual steps | Implemented |
| Plans: owners, instructions, deadlines, order, files per owner | Implemented. A person starts each plan unless the Chief of Staff's profile allows controlled autonomy |
| Parallel and sequential work, handing results over | Implemented |
| Late, stuck and failed work, questions, risks, contradictions | Implemented. Imboni notices lateness and failures itself. Risks and contradictions depend on the model |
| Executive reports, accepting them or asking for changes | Implemented. Figures counted by Imboni are kept apart from the AI's text |
| Messages between AI employees, with history | Implemented |
| Company objectives | Implemented |
| Usual steps for a won customer project | Implemented as a template. Companies can't write their own for the Chief of Staff yet. They can build a workflow |
| Recording a won deal in a CRM, sending a contract for signature | **Unavailable**. ATLAS records it as a task result inside Imboni |

## Platform administration

| Feature | Status |
|---|---|
| Companies: search, suspend, reactivate, change subscription | Implemented |
| Accounts: search, suspend, reactivate | Implemented |
| Plans and limits | Implemented. **No prices** |
| Platform health: background jobs and stored documents | Implemented. No server or error monitoring |
| Opening and closing company registration, pausing AI for every company | Implemented |
| Administrators and platform audit log | Implemented |
| Payment, invoices, end of trial | **Unavailable**. Nothing happens when a trial ends |

Nothing is deployed. Everything runs locally. The files and steps for a [test deployment](deployment.md) are ready and were tried locally: the image builds, all four services start from it, and the backend tests pass through a transaction pooler.

## Known limits

- **Administrators sign in with a password only.** Add two-step sign-in before real customers use the platform.
- Neither API has rate limiting of its own. Supabase limits sign-in attempts.
- Signing out ends the session in that browser. A token already issued stays valid for up to an hour, but suspending or removing someone blocks them immediately.
- Everyone whose role can see tasks, messages or documents sees the whole company's. Department limits apply to changing them, not to reading.
- If the database fails at the exact moment a document is saved, its file can remain in storage without being listed.
- The CI workflow has not run on GitHub yet.
