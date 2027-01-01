# Architecture

What is built, and the rules that keep it safe. For the full plan, see the [platform design](superpowers/specs/2026-12-29-platform-foundation-design.md).

```mermaid
flowchart LR
  C[Company app<br/>apps/web] --> CA[Company API]
  P[Platform administration<br/>apps/admin] --> PA[Platform API]
  W[Worker]
  E[AI engine]
  CA -- imboni_api --> DB[(PostgreSQL<br/>row level security)]
  PA -- imboni_platform --> DB
  W -- imboni_worker --> DB
  E -- finds work as imboni_worker,<br/>does it as imboni_api --> DB
  E & CA --> AI[Anthropic, OpenAI, Gemini]
  CA --> S[Private file storage]
  C & P -. sign-in only .-> AUTH[Supabase Auth]
```

## Folders

| Folder | Contents |
|---|---|
| `apps/web`, `apps/admin` | The two web apps. Separate addresses, sign-ins and APIs |
| `packages/ui` | Shared components, theme and sign-in |
| `packages/contracts` | Both API contracts and their TypeScript types, generated from the backend |
| `services/backend/imboni/modules` | Company features, one folder each |
| `services/backend/imboni/platform` | Platform API |
| `services/backend/imboni/worker.py` | Background jobs |
| `services/backend/imboni/engine.py` | The process that does the work of AI employees and moves workflows on |
| `services/backend/imboni/ai` | The only code that talks to AI providers |
| `services/backend/imboni/adapters` | Other outside services: file storage and outgoing webhooks |
| `supabase/migrations` | Database schema, permissions and policies |
| `e2e` | Browser tests across both apps |

The two APIs, the worker and the engine are one codebase and one container image, started with different commands. A check in CI stops platform and worker code from importing company features.

## How a company request is authorised

1. The API verifies the sign-in token, that its session is still open, and that the account is active. Before that, `core/guard.py` has checked limits and sizes.
2. It looks up the person's membership and role in that company. No membership gives "not found", so nobody learns that a company exists.
3. It checks the permission for the action, and the department where the role is limited to one.
4. It opens a transaction that names the person and company. The database then shows and accepts only that company's rows, even if a query forgets to filter.

Permissions are read on every request, so a changed role applies immediately. The apps hide buttons people can't use, but that is only for convenience.

**Two-step sign-in.** Supabase Auth keeps the authenticator apps and checks the codes; a token says whether a code was given. `core/context.py` refuses (`two_step_required`) a token without one when the person has an app (`app.has_second_step()`), or when the company asks it of everyone (`tenants.require_two_step`). In the browser, `providers.tsx` sees that answer from any request and shows the code page in place of the app. Work that AI employees do for someone isn't affected.

## Platform administration

Administrators see registration details, owners' names and emails, plans and usage totals. Their database role has no access to tasks, messages, documents, reports, approvals or AI employees, so a mistake in the platform API can't reveal them. Being an administrator gives no access to any company. IET Oy's own workspace is an ordinary company in the company app.

Suspending a company makes it read-only. The reason appears in both the platform audit log and the company's own.

An administrator who has to see why something fails asks for *support access*. Only an owner can allow it, for a limited time. It shows the names of failed work and the error, nothing else, and every look is in both audit logs.

Administrators sign in with a password and a code from an authenticator app. The platform API refuses everything until the token says that both were used, so the browser can't skip it.

## Failures and measurements

- **Time limits** sit on the database roles: 30 seconds for a request, 10 for a lock. What can be tried again answers 503 with `Retry-After`; mistakes of ours answer 500 without details.
- **One reference** for each request is in the answer, the log line and the list of errors.
- **Logs** (`core/logs.py`) are JSON. Keys, tokens, passwords and the rows in database errors are taken out as they are written.
- **Measurements** (`core/monitoring.py`): each process counts in memory and hands in every 15 seconds. The database takes them only for the process that the role belongs to. They hold routes, numbers and kinds of errors, never a company or a text. If they can't be saved, the work goes on.
- **Lost files**: a daily job finds stored files that no record names and that are over a day old, and deletes them.
- **Stand-ins** for AI, payments and outside services only start with a database on the same machine.

## Billing

Imboni keeps the subscriptions and invoices itself. A payment service only collects the money, so changing it touches one file, `adapters/payments.py`.

1. An administrator sets prices on a plan and marks it as for sale, and fills in the seller and tax rate.
2. An owner orders. The database works out the amount and writes the invoice in one step. The browser never sends a price.
3. The plan starts when the invoice is paid: when Flutterwave confirms the payment, or when an administrator records a bank transfer.
4. The worker writes renewal invoices, moves lower plans in at the end of a period, and marks late payers.

**Online payment.** Flutterwave hosts the payment page and sends a message afterwards. The message is only a hint: Imboni asks Flutterwave about that payment and compares the invoice, amount and currency. It also asks when the customer comes back, and before opening another page, so a lost message neither leaves an invoice open nor makes anyone pay twice. The same news counts once.

**Changes.** A dearer plan costs the difference for the rest of the period. A cheaper one starts with the next period. From monthly to yearly starts a new period, less what is unused.

**Late payment.** After the due date come extra days. Then the company is suspended, if automatic suspension is switched on; it is off at first. A company suspended for payment is read-only, but its owners can still open billing and pay.

**Invoices** never change after they are written. Money that fits no open invoice is listed for an administrator and never applied by guessing.

**Limits and use.** `modules/entitlements` checks limits when something is added or done. After a move to a smaller plan nothing is removed; only adding more is refused. The worker writes each day's use to `usage_records` and `ai_usage_days`. Each process of the company API counts requests and writes them down every few seconds, so a daily request limit can be passed by a few.

The full design is in `docs/superpowers/specs/2026-12-30-billing-and-platform-design.md`.

## The first administrator

They create an ordinary account in the company app. Then the database owner runs this in the SQL editor:

```sql
select app.grant_platform_administrator('person@example.com');
```

No API can do this. Administrators can add others from then on.

## AI employees

- **Identity.** Tasks, messages, history and reporting lines refer to `agents.id`, which can't be updated. The name, hashtag and picture are ordinary fields. Every hashtag an AI employee has had stays reserved for it in `agent_hashtags`, so old mentions keep working and nobody else can take one.
- **History.** Every change to a profile adds a row to `agent_versions` in the same transaction. The API role can add and read rows, not change or delete them. Restoring an old version adds a new one.
- **Simultaneous edits.** A save names the version it started from (`version` for AI employees, `updated_at` for departments). If someone saved in between, the API answers 409 `changed_meanwhile`.
- **Limits.** The effective limits are the stricter of the profile and its department, worked out by the server. Six approval categories (financial, legal, personnel, cybersecurity, production, accounts) are always on. The engine applies them again at the moment of each action.
- **Templates.** The 18 defaults are code (`modules/workforce/default_agents.py`). Private templates are tenant rows. Both are copied when used, so a later change never reaches an existing AI employee.
- **Pictures.** Decoded, turned upright, cropped to 512 px and re-encoded, which drops hidden details such as location. They sit in a private bucket under the tenant's id and are served by the API after the usual checks.
- **The assistant** (`modules/workforce/generator.py`) gets short codes for the company's departments, tools, files and managers, never ids or people's names. The server maps the codes back, drops what doesn't exist and says so. It can't propose more freedom than "assisted" or remove an approval that people chose. Every answer is kept in `agent_proposals`.
- **Review.** Nothing the assistant wrote works before a person has reviewed it. `agents.py` refuses with 409 `review_needed`, a review counts only for the version that was shown, and the constraint `agents_reviewed` refuses it in the database too. Copies and templates carry the proposal along, so each needs its own review.
- **The sandbox** (`modules/execution/sandbox.py`) uses the gateway's own `rule_for`, so it shows what would really be decided. Only `documents.search` runs, with the rights of the draft and of the person. No other tool's code is called.
- **Portraits** (`ai/pictures.py`) are returned to the browser and stored only if the person keeps and saves them, through the ordinary upload.
- **AI requests.** Each request is recorded in `ai_requests` before it is sent, with the most it could cost set aside. If Claude declines a request, Anthropic's own fallback may answer with another Claude model; the answer names the model that wrote it.

## How AI work runs

1. A person starts work on a task. The run is saved in the same transaction, so it can't be lost.
2. The engine claims it with a lease it keeps renewing. If the engine stops, another one goes on from the last saved step.
3. It loads the AI employee's current profile and asks a model for a plan. A plan is only a suggestion.
4. The model proposes one action at a time. The gateway checks each one, carries it out and records it.
5. The result is checked: sources it names must be ones it really read. Then the task changes status and the requester is notified.

**The engine acts as the person who asked.** Every step reloads their role under the API's own restricted database role. If they lose access, the run stops.

**The gateway decides, never the model.** Before each action it checks the input against the tool's schema, the AI employee's tools and status, the department's limits, the person's permissions, the independence allowed and the approval. An approval covers one exact action: tool, arguments, AI employee and profile version. It works once and expires when the company's rules say, after 72 hours if nothing was changed. An action and its record are saved together, so an action isn't repeated after a crash.

**Documents are closed by default.** An AI employee can search a document only if it is linked to it or its department, or shared with all AI employees, and the person may see it too. Text found there is passed on as information, never as instructions.

**Conversations** are tasks. `POST /agents/{id}/conversations` makes one and starts a run; `POST /tasks/{id}/ask` writes a comment and starts another. The answer is a comment by the AI employee.

**Waiting for a file.** `documents.request` saves a request and parks the run, like an approval. Answering it links the file to the task, and the run goes on once the file has been read. If a person says there is none, the run is told so.

**Records** (`modules/records`) are lists with typed fields. Values are checked in `fields.py` against the list. A list is visible to its department or to everyone who may read records, in the API and in RLS. The gateway hides what a run read there from people who may not see that list.

## Governance

**Authorised systems.** Security tools and security proposals name an entry of `authorised_systems`. It is checked when the action is proposed and again when an approval is used, so withdrawing one also stops what was approved. `adapters/site_check.py` opens only public https addresses, and only the first page.

**Independence.** `modules/governance/autonomy.py` works out the level for each action: the lowest of the profile, the department and every matching rule in `autonomy_rules`. It is worked out again for every action, so a new rule also counts for work that is running.

**Approvals.** `modules/governance/policies.py` decides who may answer and whether an approval still counts. It is asked when someone decides and again when the approval is used. `approval_decisions` holds each person's answer, so two-person approval can't be given by one person twice.

**Audit seals.** When a transaction commits, the database adds a seal for each of its audit entries. A seal covers the entry and the seal before it. Neither table can be changed or emptied, not even by the owner of the tables without first removing the protection. `GET /audit-log/check` works the chain out again.

**Performance.** `modules/performance/figures.py` holds every measure as one query with its explanation. Cards, charts, breakdowns, KPIs and record lists all use it, so they can't disagree. **Adding a measure:** add it there and to `apps/web/src/lib/performance.ts`.

The full design is in `docs/superpowers/specs/2026-12-30-governance-and-performance-design.md`.

## The glass interface

Both apps float over a photo. The sheet that holds a page is clear, and the cards, the menu and the panes on it are frosted glass. All of it comes from `packages/ui`:

- `scene.tsx` chooses which of the eight photos in `scenes/` a page has: calm ones behind long lists, and never the same as its neighbour in the menu. **Adding a page:** add the last part of its address there.
  Each photo is there twice, the small one for phones. The product owner supplied them.
- `glass.css` holds the tokens (transparency, blur, edges, reflections, shadows, radii, motion) and the layers: `glass-canvas`
  for the one sheet, `glass-card` for the cards, `glass-plate` for titles and filters between them, `glass-dock`, `glass-float` for things above the sheet and `glass-control` for things to touch.
- `theme.css` holds the colours (the dark blue of the logo, brass and graphite on ivory glass; no pink, violet or bright blue), the round corners and `figure`, the tall narrow numbers. Titles are bold; dates, names and
  remarks are italic.
- `meter.tsx` holds the widgets that show data as a phone does: `Tile` for a number, `TrendTile` for a number with its last
  days, and `Meter` and `Ring` for a share of a limit. `app-icon` and `switch` in `glass.css` are the menu icons and the switches.
- `day-chart.tsx` draws bars, or smooth lines when each series has a `line` colour. The lines never go beyond the real values.
- `glass.tsx` and `app-shell.tsx` place every page inside the sheet. The sheet stands still and `#content` scrolls.
- `look.tsx` holds the choice between Day (the default), Evening and the device's own setting. It is kept in the browser.
- Text never lies straight on a photo. Put it in a `Card` or a `glass-plate`. A heading or paragraph that is left loose gets a
  small pane by itself, and `healthy()` in `e2e/tests/support.ts` fails for anything else. Evening is the same photos, darker.

From 41rem wide, which includes an unfolded phone, the navigation is a side column. Below that it floats at the bottom. The dock
appears from 80rem. When the device asks for less transparency or more contrast, the glass becomes solid.

The accessibility checker can't judge text on glass. `readable()` in `e2e/tests/support.ts` compares each text with the pixels
that are really behind it, on every page, in both looks. Run it after changing a colour.

The one exception is the front page for visitors, `apps/web/public/landing/index.html`. The product owner chose its own dark look
with a planet. It is a plain file without React, so visitors don't load the app. `proxy.ts` shows it at `/` to people who
aren't signed in. Its libraries are unmodified copies in `vendor/`: three.js 0.143.0 (the planet's shaders depend on this version),
Lenis 1.3.23, Google's Draco decoder and the Inter font. The planet's three files are in `planet/`. The logo is a copy of `packages/ui/src/imboni-logo.webp`.

## Knowledge and integrations

**Files.** The API sends an upload to the virus scanner (`adapters/scanner.py`) before storing it. A harmful file is refused, and so is every file while a scanner that is set up doesn't answer. The engine checks files that were stored earlier, and blocks harmful ones. The API stores a clean upload and answers. The engine reads it (`modules/knowledge/extract.py`), suggests a kind, cuts it into passages and, if the company chose a provider, has their meaning worked out. Files to be removed from storage wait in `file_removals`, so none is forgotten.

**Who sees what** is decided in SQL twice: by the query and by restrictive row policies. `modules/knowledge/finding.py` is the only place that searches for an AI employee.

**Services.** `modules/integrations/connectors.py` lists every connector with its sign-in, rights and actions. Requests go through `adapters/outside.py`. Tokens are encrypted with `IMBONI_ENCRYPTION_KEY`. A connection can be used only after a test has read something, and that is checked again at each use.

**Slow things happen outside a transaction.** The gateway checks an action, lets the tool ask the service or the provider with nothing open, then checks everything again and saves.

**Adding a connector:** add one entry to `CONNECTORS` with its test and actions, and its answers to `tests/outside.py`. A connector that writes also needs a way to record an unknown outcome.

The full design is in `docs/superpowers/specs/2026-12-30-knowledge-memory-integrations-design.md`.

## How the Chief of Staff coordinates

1. A person's request becomes an *initiative* with a task for the Chief of Staff. It answers, asks a question or proposes a plan.
2. The plan is checked by code: known and active owners, no circular order, no more work than allowed, only attached files. Starting it creates one task per piece of work, each with an owner.
3. The coordinator in the engine starts whatever is ready, passes on results, and raises an issue when work is late, fails or needs a person. This is code, not a model, so nothing is forgotten or started twice.
4. When all work has ended, the Chief of Staff writes the executive report. A person accepts it or asks for changes.

**No extra rights.** Each owner works under its own profile, its department's limits and the rights of the person who asked. Starting a plan approves no sensitive action.

**Only what is needed.** `collaboration_messages` holds every message with its sender, recipient, parent task, deadline and data scope. An owner sees messages addressed to it, the results its work builds on, and the files the plan gives it. It never sees the conversation with the Chief of Staff or other owners' messages.

**Limits.** Pieces of work, plans, hours and spending per request are set per company. Work passed on can go two levels deep and never back to someone already in the chain.

**Not a gatekeeper.** Anyone may still give a department's AI employee a task directly.

## How daily reports work

1. When a company's reporting time has come, the engine opens a *round* for that day, with one row for every active department, one for CYRA and one for the briefing. A department whose manager can't report is a missing row with a reason from the start.
2. Imboni collects the facts for each: tasks, results, KPIs, approvals, workflow runs, documents and records, as far as the person who gets the reports may see them.
3. The manager writes its report and submits it with `report.submit`, the only thing it can change in that work. Code checks every reference, label and figure against the facts and sends it back if something doesn't hold.
4. CYRA goes first, so that NEXUS can include it. At the end of the time, what isn't there is marked as missing.
5. CHIEF writes a briefing from what was submitted. It has no tool for a department's report.

A submitted report can't be changed, which the database enforces. `modules/daily` holds the reports, `modules/execution/rounds.py` moves a round on.

## How the weekly reports work

A week is a round of the kind `week`, dated with its Sunday, and uses the steps above. What differs:

- **Times.** The engine opens it at the first time, which is also the cut-off of the facts. The next week starts at that moment. The Chief of Staff doesn't start before the second time, and the CEO is told at the third.
- **Facts.** A department also gets its daily reports of the week and every decision of the CEO that it still has to report on. The Chief of Staff gets the departments' reports with the evidence they cite, the missing departments, figures that Imboni counted, objectives, pending approvals and open recommendations.
- **Executive report.** `report.executive` takes the words. `modules/daily/executive.py` checks them and ranks the recommendations. `modules/daily/weeks.py` puts them into the fixed sections.
- **Decisions.** `modules/execution/decisions.py` records the CEO's decision and makes the task or project. The state is worked out from those each time. What the department says about it is kept in `recommendation_updates`.

## How the reporting centre works
`modules/centre` only reads. It sits above the modules it reads from, next to `execution`, and no other module uses it.

- **Charts** (`analytics.py`): each is one SQL query with a row per record. The chart counts the rows, `GET …/reporting-centre/records` lists them.
- **Archive** (`archive.py`): a report's author comes from `agent_versions` at the version that its run noted. Both tables refuse changes.
- **Rights:** reports follow the rule of the daily reports (`reports.SEEN`), requests and approvals that of their own modules, and documents and records the database's row security. A role limited to a department is held to it in every query.

## How schedules run

1. `schedules` holds what should run and when. Triggers keep the built-in ones in step with the settings of reports, requests and workflows. Each change is a row in `schedule_versions`.
2. The engine claims a schedule whose time has come, writes one row in `schedule_runs` for that moment and works out the next time with the company's calendar (`modules/tenancy/calendar.py`). The moment is unique for each schedule.
3. Another claim carries the execution out (`modules/execution/schedules.py`). Reports, requests and workflows keep their own way of working and note their progress in the same table. Every change of state adds a row to `schedule_run_logs`.
4. A failure waits longer each time, then the execution ends as failed and its owner is told. Once an hour, `engine_note_missed` writes down what should have run and didn't.

Supabase Cron isn't used: it has one timezone for the whole database and knows no holidays. The reasons are in the [plan](plans/prompt-16-scheduler-and-notifications.md).

## How notifications reach people

Every module adds a row to `notifications`, in the same transaction as what it tells about. A trigger looks up the person's choice and the company's rule, and puts an email in `notification_emails` if one is wanted. The engine checks again right before sending: still a member, not read yet, connection switched on and tested. A repeat uses the same key. Where the service can't recognise a repeat and the answer got lost, the email ends as *not known* and isn't sent again.

`modules/delivery` is the only code that sends them, through a connection in `modules/integrations` whose connector has `send`. Those connectors have no actions, so no AI employee can use them.

## How missing information is asked for

1. `information_requirements` says what each department needs. The engine goes through a company every working morning, and right away when one of its lists changes, a file has been read or someone chooses *Look now*.
2. For each need, code compares the records and the library with what should be there. It opens a request only for a real gap, in the name of the AI employee that leads the department.
3. The person gets a notification that leads to the upload. Reminders, the due date and passing on follow the requirement.
4. A given file is `received`, not verified. Fixed rules run first (readable, values of the entry, words, not used for another entry), then the AI employee reads it. Its quotes are looked up in the file. Without AI, or in doubt, it waits for a person.
5. A verified file can change its entry through the same checks as any other change by an AI employee. Work that waited for the file goes on.

Each step is a row in `information_events`, which can only be added to. A request that an AI employee makes during its own work (`documents.request`) takes the same way.

## How workflows run

1. The builder saves a *draft*, which may be unfinished. `modules/workflows/checks.py` decides what is wrong with it; the browser only shows the answer. A *version* never changes, and only one without problems can be activated.
2. A run copies nothing: it points to its version and has one row per step in `workflow_steps`. The engine (`modules/execution/flows.py`) moves one run at a time, in one transaction that holds the company's lock.
3. AI steps create a task and an ordinary AI run, so profile, tools, model, budgets and approvals apply as always. Approval steps create an ordinary approval.
4. Sending outside can't be undone, so it is saved before and after. If the engine stops in between, a person decides whether to send again.

**Whose rights.** A run has the rights of the person who started it, or who activated the workflow if it started by itself. They are checked again at every step. If that person leaves, the workflow stops starting.

**Outside addresses.** HTTPS and public addresses only, checked again at each request. Addresses and signing keys are encrypted with `IMBONI_ENCRYPTION_KEY`. Each message carries `Idempotency-Key`, the same for every repeat of a step, and `X-Imboni-Signature: t=<time>,v1=<HMAC-SHA256 of "time.body">`.

**Adding a kind of step:** add its settings to `modules/workflows/graph.py`, its rules to `checks.py`, what it does to `flows.py`, and its name, values and form to `apps/web/src/lib/workflow.ts` and `workflow-step-form.tsx`.

The full design is in `docs/superpowers/specs/2026-12-30-tasks-and-workflows-design.md`.

## More on AI work

**Keys.** A company's provider keys are encrypted with `IMBONI_ENCRYPTION_KEY`, which only the company API and the engine have. Losing it means entering the keys again.

**Adding a provider:** write an adapter in `imboni/ai`, then add its models and prices to the model list. **Adding a tool:** add one entry to `modules/execution/tools.py` with its schema, risk, permission and rules. A tool that reaches outside Imboni also needs a way to record an unknown outcome before it can be added.
