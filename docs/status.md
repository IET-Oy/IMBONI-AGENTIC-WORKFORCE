# What works today

Updated 2027-01-01, after Prompt 16 (scheduler and notifications). **Imboni is not ready for production.** Why, point by point: [readiness report](production-readiness.md).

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
| Describing an AI employee in words, and getting a complete profile with reasons to edit | Built, **awaiting credentials** (see AI engine). Tried with a stand-in, never with a real model |
| Changing an AI employee in words, choosing which parts of the answer to use | The same |
| Review before a profile that the assistant wrote may work, recorded with the person's name | Implemented, in the API and the database. Copies and templates need a review of their own |
| Portraits drawn by AI | Built, **awaiting credentials**: they need an OpenAI or Google key. Never tried with a real one |
| Sandbox: what each tool may do, and what its files say | Implemented. Search in the text needs no AI |
| Sandbox: a sample task | Built, **awaiting credentials**. Only searching files really happens. Other tools show what would happen |
| Variations of an AI employee | From a template or an existing one, with the assistant. Without it: duplicate and edit |
| AI writing help for single texts | **Awaiting credentials** (see AI engine) |
| KPI targets | Implemented, see Governance and performance |
| Tasks and workflows | Implemented, see below |
| Messages in channels | Implemented, between people. AI employees can post as part of their work, but don't answer in channels. Talk to them on their own page. The page checks for new ones every five seconds |
| Documents | Implemented, see below |
| Approvals | Implemented, see Governance and performance |
| Reports | Implemented: one kind, company activity, created on request |
| Dashboard and audit log | Implemented, from live records |
| Integrations | See below. Outgoing connections send values to an https address, such as an n8n webhook. A built-in n8n is **unavailable** |
| Plan limits | Implemented and enforced by the server, see Billing. The numbers are provisional |

## The 18 AI employees

All 16 department managers, CHIEF and CYRA are in every new company, as drafts that the company looks through and activates. Each has done realistic work of its department in a test, with the real tools, rights and approvals. **The AI in those tests was a script**, so they prove what each one can and can't do, not how well a real model writes.

| Feature | Status |
|---|---|
| Job for each: responsibilities, skills, knowledge it needs, reports, tools, limits, KPIs, when it turns to a person. All of it can be changed | Implemented |
| Talking to an AI employee, and asking it again on a task | Implemented. It answers in the task's conversation, not in channels |
| Asking a person for a missing document and going on when it arrives | Implemented. The file is checked first, see [below](#asking-for-missing-information) |
| Records of each department, such as invoices, leave, leads, suppliers, assets | Implemented: 29 lists to start with, and a company can make its own. They aren't connected to accounting, payroll or other systems |
| Systems for security work, with an end date | Implemented. For a website, CYRA sees whether it answers, its certificate and its protections. **Tried with a stand-in website only** |
| Scanning for weaknesses, watching networks or devices, changing security settings | **Unavailable**. CYRA works from the reports and files it is given, and can propose changes that a person carries out |
| Reports "every month" and similar | The profile says what is due. To get one by itself, the company sets up a schedule. Daily and weekly reports come by themselves, see below |
| Notice under JUSTUS's work that it isn't legal advice | Implemented by the server, and can be changed |

A company that existed before gets the lists with *Add missing defaults* on the Records page. Its AI employees keep their profiles until someone chooses *Restore default*.

## Daily reports to the CEO

Tested with all 16 department managers, CYRA and CHIEF at once. **The AI in those tests was a script**, so how good a real model's reports are is not known yet.

| Feature | Status |
|---|---|
| A report from every department, Monday to Friday, at a time and on the days the company chooses, in its own timezone | Implemented. No reports on Saturday and Sunday |
| All 15 parts, each line with its evidence and how sure it is | Implemented. Tasks, KPIs, approvals and missing documents come straight from the records. Imboni refuses references and figures that the records don't hold. Judgement in a report is the AI's |
| CYRA's internal report, brought into the one of NEXUS | Implemented |
| Missing and late reports, with the reason, and asking again | Implemented. Nobody writes a report in another's place |
| Briefing by the Chief of Staff | Implemented, from submitted reports only |
| Contradictions between a report and the records | Implemented as fixed comparisons. The Chief of Staff can add what it notices |
| Asking the author, giving it a task, approving or rejecting a recommendation | Implemented. Approving carries nothing out |
| Earlier reports and trends | Implemented |
| Holidays and other days off | Implemented: no daily report is due on them |
| The report itself by email | **Unavailable**. An email can say that it is ready |

One full round is up to 18 pieces of AI work, which count towards the plan's daily limit. A department without an active manager is shown as missing.

## Weekly reports and the executive report

Tested with all 16 department managers, CYRA and CHIEF over several weeks in a row, in the browser too. **The AI in those tests was a script**, so how good a real model's executive report is is not known yet.

| Feature | Status |
|---|---|
| Sunday 06:00 departments, 07:00 Chief of Staff, 08:00 delivery, in the company's own timezone | Implemented. Times can be changed, and Monday can be chosen |
| Period Monday to Sunday, with the cut-off shown | Implemented. What happens on Sunday after the cut-off is named as not known yet, and is in the next report |
| A weekly report from every department, with CYRA's part in the one of NEXUS | Implemented, on the same evidence and checks as the daily ones |
| The executive report with its 21 sections, recommendations always last | Implemented. Departments the company added itself come after the 16 |
| Missing departments, with what the CEO can't judge because of it | Implemented. A report that passes over one is refused |
| Recommendations with evidence, assumptions, department, priority, benefit, time and need for approval | Implemented. Ranked by a fixed sum of four ratings, which the AI gives and the CEO sees |
| Approve, reject, ask for analysis, assign, make a project, set a deadline, follow | Implemented. A yes never replaces a later approval |
| What came of each decision, in the next weekly reports | Implemented. The state comes from the task or project, the words from the department's AI employee |
| By email, as a PDF file | **Unavailable**. The page can be printed |

A full week's round is up to 18 pieces of AI work on that day.

## Reporting centre

One place for the CEO, in the menu under Work.

| Feature | Status |
|---|---|
| First page: daily and weekly status, missing reports, requests, overdue documents, approvals, serious risks, open recommendations, earlier decisions, every department | Implemented |
| One department: newest reports, KPIs, earlier reports, two periods side by side | Implemented |
| Reader: list of sections, evidence that opens, linked tasks and documents, messages between AI employees, comparison | Implemented |
| Recommendations: search, filters and all actions | Implemented |
| Nine charts with filters. Every number opens the records behind it | Implemented |
| Money: invoices, bills and expenses from the company's own lists | Implemented, as complete as those lists |
| Archive: search in all reports, with the name, version, setup and AI model of that time | Implemented |
| Export, reports by email, forecasts | **Unavailable** |

The tests use a script in place of a real AI. They prove what is counted and shown, not how good a report is.

## Schedules and notifications

Tested with two engines at once, crashes, summer time, holidays and services that are away. **The email services in those tests were stand-ins. No email has reached a real inbox yet**, and the AI was a script.

| Feature | Status |
|---|---|
| One page with everything that runs by itself: when, next time, last result | Implemented |
| Own schedules: hourly, daily, weekly, monthly, quarterly, every few days, or when something happens | Implemented. They make a task for a person or an AI employee, a company report, or a check of the AI employees |
| Timezone, working days, holidays and other days off for each company | Implemented. Public holidays come from a public list, to be confirmed by a person |
| Record of each execution: planned and real time, timezone, version, AI employee, repeats, result, who was told, errors, log | Implemented, also for reports, requests and workflows |
| Repeats with longer waits, going on after a crash, nothing twice | Implemented |
| Missed times | Implemented: written down, and made up for once where chosen |
| Pause, resume, change, switch off, run now, versions | Implemented. Built-in schedules are changed in their own settings |
| Notifications in the app: messages of AI employees, requests, reminders, overdue work, reports, approvals, failures, passing on | Implemented |
| Choices for each person, rules for the company | Implemented |
| By email, at once or as a daily summary | Built, **awaiting credentials** |
| Knowing whether an email arrived or was read | **Unavailable**. *Sent* means that the service took it |
| Text messages, push messages | **Unavailable** |

## Asking for missing information

Tested from the missing receipt to the changed entry, in the browser too. **The AI that read the files was a script**, so how well a real model judges a file is not known yet. The fixed rules don't depend on it.

| Feature | Status |
|---|---|
| What each of the 16 departments and CYRA needs, how often and from whom | Implemented: 82 to start with, all of it can be changed |
| Noticing what is missing, late or out of date, and asking without being told | Implemented, every working morning, when a list changes, and with *Look now* |
| Looking in the company's records and library first | Implemented. A file in the library is found by its name, then checked like any other |
| Looking in connected outside services first | **Unavailable** here. An AI employee can look there during its own work |
| Reminders, passing on to the supervisor and then the CEO | Implemented, in the app, and by email where chosen |
| Giving the file from the message or the request | Implemented |
| Checking a file | Implemented: fixed rules, then the AI employee, or a person where the company wants one. Scans depend on text recognition |
| Changing the entry afterwards | Implemented. Alone only if the AI employee has the highest independence for records, otherwise a person confirms |
| Open requests in the daily reports | Implemented |

A company that existed before gets the defaults with *Add missing defaults* under *What is needed*. New companies are asked from the next working morning.

## Interface

| Feature | Status |
|---|---|
| Frosted cards that float over eight photos, on every page of the company app and platform administration, with content shown as on a phone | Implemented |
| Day (the default) and evening looks, or the device's setting, chosen under Your account | Implemented. Kept per browser |
| Layouts for phones, folded and unfolded phones, tablets, desktops and large monitors | Implemented. Tested at those sizes in Chromium, not on real devices |
| Finding a page by name (Ctrl or Command with K), and a dock with shortcuts on large screens | Implemented |
| Workforce Simulator | **Unavailable**: not built |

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
| Reading from connected outside services | Built, **not tried with a real service** |
| Tools that change something outside: sending email, invitations, CRM and accounts | **Unavailable** |
| Memory: task, AI employee, department and company, plus the run's own conversation | Implemented. A note for future work waits for a person. Notes can end on a date and name the files they came from |
| Budgets for a run, AI employee, department, company and plan | Implemented and checked before each request |
| Costs | **Estimates** from published list prices, not invoices |
| Traces, request log, provider health, notifications | Implemented |

## Governance and performance

| Feature | Status |
|---|---|
| Four levels of independence, by company, department, AI employee, tool and kind of action | Implemented. The strictest rule wins, and a rule can only lower |
| Approval centre: exact action, reason, evidence, risk, impact, history; approve, reject or ask for changes | Implemented. The reason and impact are the AI employee's own words and are labelled so |
| Who approves what: anyone with the right, company-wide approvers or an owner; one or two people; how long a request lasts | Implemented |
| Approving routine actions beforehand, with a daily limit and an end date | Implemented, for actions inside Imboni only |
| Payments, contracts, personnel decisions, security, account and production changes | An AI employee can **propose** them. After approval **a person does it** in the real system and records it. Imboni can't carry them out |
| Checking an approval again at the moment of use | Implemented |
| Audit log: messages, AI plans and results, tools, approvals, data, settings, administrators | Implemented. It says that a message was sent, not what it said |
| Showing whether the log was changed | Implemented as a chain of seals with a check code. Someone with full control of the database could rebuild the whole chain, so keep a code outside Imboni |
| KPIs that Imboni counts itself, and KPIs whose results people record with their source | Implemented |
| Performance of the company, a department or an AI employee: dates, comparison, charts, records behind each figure, alerts | Implemented, from real records only. Without data there is no figure |
| Figures from outside systems such as revenue | **Unavailable**. People can record them as KPI results |

## Knowledge

| Feature | Status |
|---|---|
| Reading PDF, Word, Excel (`.xlsx`), CSV, text, Markdown and pictures, with OCR for scans in 11 languages | Implemented. OCR makes mistakes on poor scans, and the app says when text came from a picture |
| Processing status, reasons for failure, reading again | Implemented |
| Versions, with going back to an older one | Implemented |
| Kind of document | Implemented as a suggestion from words in the file, until a person confirms it |
| Virus check before a file is stored, and later for files stored before there was a scanner | Implemented with ClamAV. **Not running on any host yet.** Without a scanner, files are stored and marked as not checked |
| Who may see a file: company, department or restricted. Confidential files | Implemented, in the API and the database |
| Giving files to chosen AI employees or departments | Implemented |
| Files of tasks and conversations kept apart from company knowledge | Implemented |
| Search in the text, also as an AI employee would | Implemented |
| Search by meaning with pgvector | Built, **awaiting credentials**: it needs an OpenAI or Google key and is off by default |
| Deleting on a date, usual periods for files and notes | Implemented |

## Integrations

**No real service has been connected yet.** All 18 connectors were tested against a strict stand-in. What they send follows the services' published formats, but only a real sign-in proves that they work. They **only read**, except the three that send notifications.

| Service | What is needed |
|---|---|
| HubSpot, Shopify, Stripe, any REST API | **Awaiting credentials**: the company enters its own key |
| Gmail, Google Calendar, Google Drive | **Waiting for setup**: IET registers Imboni at Google. Reading Gmail and Drive also needs Google's app verification before customers can use it |
| Outlook, Microsoft Calendar, Teams, OneDrive | **Waiting for setup**: IET registers Imboni at Microsoft |
| Slack, Salesforce, QuickBooks Online, Xero | **Waiting for setup**: IET registers Imboni at each |
| Resend, for sending notifications | **Awaiting credentials**: the company enters its own key and a sender on its own domain. Written from knowledge of its interface, because its pages could not be read here |
| Gmail and Outlook, for sending notifications | **Waiting for setup**, as above, with permission to send |
| Email written by AI employees, calendar invitations, changing CRM and shop records, built-in n8n | **Unavailable**, listed as planned |

Sign-in, keys, tests, log, choosing AI employees and disconnecting are implemented for all of them.

## Tasks and workflows

Tested end to end, including two AI employees, an approval, a pause, a crash and a failed step. AI answers and outside systems were stand-ins, so **no message has gone to a real outside system yet**.

| Feature | Status |
|---|---|
| Tasks for people and AI employees: projects, priority, dates, subtasks, waiting for other tasks, files, results, comments with replies, progress, history | Implemented |
| Approval of a finished task by someone else | Implemented |
| Overdue tasks: the owner is told, later the manager | Implemented, in the app, and by email where chosen |
| Workflow builder: 13 kinds of steps, drag and drop, keyboard, and a list view for touch and screen readers | Implemented |
| Checking, versions, activating, switching off | Implemented |
| Starting by hand, on a schedule, by an event in Imboni, or by an AI employee | Implemented |
| Running: checkpoints, automatic repeats, pause, stop, try again, time and cost limits | Implemented |
| Dashboard, runs, steps, costs, log | Implemented. AI costs are estimates |
| Sending to outside addresses | Built, **not tried with a real system** |
| Days off in workflow schedules | Implemented, with *working days only* |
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

## Billing

| Feature | Status |
|---|---|
| Trial, monthly and yearly subscriptions, renewal, ending and keeping, history | Implemented |
| Moving to a dearer plan at once, to a cheaper one at the next period | Implemented |
| Plans with prices | Implemented. **No real prices are set** |
| Invoices and receipts, to print or save as PDF from the browser | Implemented. Sending them by email is **unavailable** |
| Bank transfer, recorded by an administrator | Implemented |
| Online payment with Flutterwave | **Awaiting credentials**. Tested with a stand-in, never with Flutterwave itself |
| Automatic charging of a saved card | **Unavailable**. Each renewal invoice is paid by the customer |
| Refunds and credit notes | **Unavailable**. Done at the bank or Flutterwave, not recorded here |
| Tax | One rate, or one for each company, set by an administrator. Imboni doesn't work out which tax applies |
| Late payment, extra days, suspension and the way back | Implemented. Automatic suspension is off until an administrator switches it on |
| Limits: people, AI employees, storage, AI work, AI credit, workflows and runs, connected services, files read, requests | Implemented, enforced by the server |
| Use by day, with trends | Implemented, from live records |

## Platform administration

| Feature | Status |
|---|---|
| Companies: search, filter, sort, suspend, reactivate, order a plan, set a subscription by hand | Implemented |
| Revenue, invoices, late payments, payments that fit no invoice | Implemented. Currencies are never added up |
| Use, AI costs, failed work and failed calls to services, for all companies and each one | Implemented. AI costs are estimates from list prices |
| Support status and note, and access to the names of failed work when an owner allows it | Implemented. A ticket system or chat is **unavailable** |
| Accounts: search, suspend, reactivate | Implemented |
| Plans, prices and limits | Implemented |
| Platform health: services, requests, failures, answer time, scheduled jobs, AI services, waiting work, errors with a reference, database, processes | Implemented, measured by Imboni itself. An address for a watcher outside exists (`/status`), but **no watcher is set up** |
| Two-step sign-in for administrators | Implemented and required |
| Removing the second step of someone who lost their phone, with a reason in the audit log | Implemented |
| Opening and closing company registration, pausing AI for every company | Implemented |
| Administrators and platform audit log | Implemented |

Nothing is deployed. A Supabase project for testing exists in Frankfurt with the database of prompts 1 to 10, and no data. The tables of prompts 11 and 12 are not there yet. The rest runs locally. The files and steps for a [test deployment](deployment.md) are ready and were tried locally: the image builds and reads a scan, and all four services started from the version of prompt 5.

## Protection and recovery

| Feature | Status |
|---|---|
| Limits on requests, for a sign-in, an address and refused sign-ins, and on the size of what is sent | Implemented in both APIs, counted per process |
| Signing out, or changing the password, ends the other tokens at once | Implemented |
| Two-step sign-in for customers with an authenticator app, a spare app, and a rule that everyone in the company needs it | Implemented. Text messages and single-use spare codes are **unavailable** |
| Logs without names, texts or keys, and a reference for every request | Implemented |
| Encrypted backup of the database and the files, a monthly check, and a restore into a new project | Scripts, tried locally. **Not scheduled**, and never tried on the hosted services |
| Known security holes in packages | Checked in CI, with weekly suggestions for updates |

How to run all of this: [operations](operations.md).

## Landing page

| Feature | Status |
|---|---|
| Front page for visitors at `/` of the company app, with links to sign-up and sign-in. People who are signed in go to their company | Implemented |
| Turning planet, for browsers with 3D graphics | Implemented. Without it, or if its files can't load, the page works on a dark background |
| Planet files, libraries and font | Served by Imboni itself. The product owner confirmed the right to use the planet files on 30 December 2026 |
| Search engines | Switched off (`noindex`), like the rest of the app, until Imboni opens to the public |
| Privacy policy, terms, prices, contact address | **Missing**. IET has to supply them |

The page says only what this list says. The dashboard on it is marked as an example.

## Known limits

- A new administrator sets up two-step sign-in with the password alone, so do it the same day. The same is true for someone who joins a company that asks for it.
- The limits on requests count per process. A flood from many addresses has to be stopped by the host in front.
- The key that locks companies' saved keys can't be exchanged without them entering those keys again.
- The virus check can't look into archives with a password, and doesn't check a file again when the list of viruses grows. Pictures of AI employees are drawn anew instead of checked.
- The assistant sends the names of departments, AI employees and up to 60 files to the AI provider, but no names of people.
- Everyone whose role can see tasks, messages or documents sees the whole company's. Department limits apply to changing them, not to reading. Documents are the exception: each can be limited.
- Files uploaded before a language was added in the document settings stay as they were read. Choose *Read again* on their page.
- If the database fails at the exact moment a document is saved, its file remains in storage until a daily job removes it.
