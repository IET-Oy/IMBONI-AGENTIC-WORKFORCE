# Production readiness report

1 January 2027, after Prompt 16, scheduler and notifications.

## Verdict: not ready for production

The code passes its checks. What stops a launch is that **Imboni has never run where customers would use it.** No test found one company reaching another's data.

| Must be done before the first customer | Who |
|---|---|
| Deploy to Supabase, Render and Vercel, and repeat the checks there | IET opens the accounts, then the steps in [deployment](deployment.md) |
| Schedule the nightly backup, and restore one from the hosted project | IET chooses where backups are kept |
| A watcher outside that wakes someone when Imboni stops | IET chooses the service and the person |
| Real AI answers: one run with each provider that is offered | IET adds the keys |
| Real email for confirming accounts and new passwords | IET connects a provider |
| One real payment, and a refund, with Flutterwave | IET's Flutterwave account |
| Privacy policy, terms, contact address, and the right to use the eight background photos | IET, with a lawyer |
| A security test by someone who didn't build it | IET |

## How to read this

- **Passed**: tried, and it worked, on a local system with real databases, sign-ins and files. AI services, payments and other outside services were stand-ins.
- **Partial**: works, with a gap that is named.
- **Failed**: required, and not there or not working.
- **Untested**: built, never tried where it counts.

What ran: **692 backend tests, 154 browser tests** (one more is skipped on phones, where dragging isn't offered), **97 unit tests**, three tests with the real virus scanner (last on 30 December), a load test, a backup check and a full restore. The same tests run on GitHub at every change.

## Security

| Requirement | Result | Why |
|---|---|---|
| Sign-in and sessions | **Passed** | Forged, expired and foreign tokens are refused. Signing out ends the token at once. Administrators need a second step, checked by the API on every route |
| Two-step sign-in for customers | **Passed** | People turn it on themselves, and an owner can ask it of the whole company. A stolen password then opens nothing: tried on every company route, and for changing the password or removing the second step. Untested on the hosted project |
| Tenant isolation and RLS | **Passed** | Every table has forced RLS. Every company route was called with another company's IDs. Tests find new tables and routes by themselves |
| Backend authorization, roles and permissions | **Passed** | Read from the database on every request, and again when an action is carried out |
| Storing secrets | **Partial** | Companies' keys are encrypted and never return to a browser, and none are in the repository's history. The key that encrypts them can't be exchanged without entering them all again |
| API validation | **Passed** | Typed input on every route, size limits, no details in errors |
| Rate limiting | **Partial** | Per sign-in, address and refused sign-in. Counted per process, and the header with the visitor's address is unproven on Render |
| File uploads | **Passed** | Bombs, disguised, broken and entity-expanding files are refused, in a process of their own with limits. Files are only ever downloaded, never opened as a page |
| Virus scanning | **Partial** | Files are checked before they are stored, tried with the real ClamAV. It doesn't run on any host yet, can't look into archives with a password, and doesn't check files again when its list grows |
| Prompt injection | **Partial** | A document that gives orders gained no rights, even with a "model" that obeyed it. How well real models resist is unknown |
| AI employees written by the assistant | **Passed** | None works before a person has reviewed exactly that version. The database refuses it too. Untested with a real model |
| Department records | **Passed** | Another department's people and AI employees can't open them, not even through finished AI work |
| Files given as proof | **Partial** | Fixed rules and a person's word stand above the AI, and nobody confirms their own file, except an owner. A forged receipt with the right amount passes, and real models are untested |
| Security work | **Partial** | Only on systems a person authorised, checked again at each step. Tried with a stand-in website, never with a real one |
| Tool restrictions | **Passed** | An AI employee is offered only its tools, and the server refuses the rest |
| Approvals | **Passed** | Tied to the exact action, checked again before use, expire, and can't be given by the one who asked |
| Audit log | **Passed** | Can only be added to. Changed, removed and added entries are noticed. Someone with full control of the database could rebuild it, so keep a check code outside |
| Known holes in packages | **Passed** | 43 were found in one picture library and 42 are gone with its new version. The last has no fix and is in a part that Imboni doesn't use |
| Protection of the web pages | **Partial** | Pages can only talk to Imboni's own services. Scripts written into a page are still allowed, because Next.js needs them |

## Reliability

| Requirement | Result | Why |
|---|---|---|
| Monitoring and logging | **Partial** | Health page, logs and references work. Nobody is told when something breaks |
| Backups | **Partial** | Encrypted, with the files, checked automatically. A wrong passphrase and a damaged file are refused. **Not scheduled, never run on the hosted project** |
| Disaster recovery | **Partial** | A backup was put into an empty second Supabase in 13 seconds: all 95 tables had the same number of rows, an old password signed in, a file opened, and the audit log was unbroken. Only done locally |
| Recovery of background work | **Passed** | A killed engine's work goes on from the last step, and nothing is done or paid for twice |
| AI services that fail | **Passed** | Repeats, longer pauses, another model if allowed, then a clear failure that a person can start again |
| Time limits | **Passed** | On every query, lock, outside call, file and AI run |
| Repeating safely | **Passed** | Payments, webhooks, jobs and messages count once |

## Performance

One company API, two engines and the database shared one computer with four cores. Six companies had 5,000 tasks and 5,000 messages each.

| Load | Result |
|---|---|
| 60 people using the app | Half of the answers within 13 ms, 95 of 100 within 116 ms, none failed |
| The most from one API process | About 230 requests a second. Its processor is the limit, so more processes carry more |
| 48 AI runs, 48 files and 60 workflow runs at once, with 60 people | Files done in 7 seconds, AI runs in 14, none failed. The stand-in answers in 0.2 seconds; real AI takes far longer |
| 20 people asking for reports at once | 95 of 100 within 325 ms |

**Found and fixed:** the dashboard's chart took 70% of the database's time. It now takes 2 ms instead of 102, and the AI work above finished in 14 seconds instead of 27. The list of channels read every message to find the newest.

**Untested:** the hosted machines, hundreds of people at once, hours of steady load, and a database with years of data from hundreds of companies.

## Tests

| Kind | Result |
|---|---|
| Unit, API, integration, tenant isolation, permissions, workflows, AI execution, failure and recovery | **Passed** |
| End to end, in Chromium | **Passed** |
| Layouts for phone, tablet, desktop and folding phones | **Partial**: at those sizes in Chromium, not on real devices, Safari or Firefox |
| Accessibility | **Partial**: automatic checks on every page pass. No one has tried it with a screen reader |

## Operational dashboard

**Passed.** Platform administration, Health: both APIs, database, sign-in, file storage, engine, scheduled jobs, schedules and emails in line, AI services, waiting work, answer times, errors with a reference, memory, processor and connections. All of it is measured, and what isn't known says so.

## Release documents

**Passed.** Deployment, settings, migrations, secrets, backups, recovery, monitoring, incidents and routines are in [deployment](deployment.md) and [operations](operations.md). The steps for the hosted services are **untested**.

## Other things that can wait, but not long

- The GitHub repository is public.
- Invitations and invoices are not sent by email. Notifications can be, once a company connects an email service. That has only been tried with stand-ins.
- Refunds aren't recorded in Imboni.
- Someone with an administrator's password could set up the second step before the administrator does. Do it on the first day.
