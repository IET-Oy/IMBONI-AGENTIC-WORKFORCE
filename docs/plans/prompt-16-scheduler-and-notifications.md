# Plan: Prompt 16, scheduler and notifications

Source: `docs/prompts/20-scheduler-and-notifications.md`.

## Reused
The engine and its claims with leases, the rounds of daily and weekly reports, the morning look for missing information, workflow starts and runs, tasks, AI runs, company reports, connected services with their encrypted keys, and the notifications in the app. None of them was replaced. They now share one calendar and one record of what ran.

## Built
| Part | Where |
|---|---|
| Tables, rules and claims | `supabase/migrations/20270104090000_scheduler_and_notifications.sql` |
| Calendar: timezone, working days, holidays, the next time | `modules/tenancy/calendar.py` |
| The record of executions, for every module | `modules/tenancy/ledger.py` |
| Schedules people set up | `modules/scheduling` |
| Planning and doing them | `modules/execution/schedules.py`, in the engine |
| Choices, company rules, sending email | `modules/delivery` |
| Services that send email | `modules/integrations/connectors.py` (Resend, Gmail, Outlook) |
| Pages | `schedules.tsx`, `schedule-page.tsx`, `schedule-dialog.tsx`, `notifications-page.tsx`, `holidays.tsx` in `apps/web/src/components` |

## Decisions
1. **Schedules live in the database and Imboni's engine carries them out, instead of Supabase Cron.** Supabase Cron knows one timezone for the whole database, no summer time of each company, no holidays and no working days. It would also need a second way to start work. The engine already runs all the time, can run more than once, and continues after a crash.
2. **One moment, one execution.** The pair of schedule and planned time is unique in the database. Two engines, a crash or a repeat can't make a second one.
3. **The result and the note that it is done are saved together.** For an AI employee, a repeat continues the same task and run. So a repeat makes no second task, report or reminder.
4. **Email can't be taken back, so it depends on the service.** Resend recognises a repeat by its key. Gmail and Outlook don't: if Imboni can't know whether they sent it, it says *Not known* and doesn't send again.
5. **Built-in schedules follow the settings that exist already**: daily and weekly reports, requests and workflows. They appear on the Schedules page with versions and executions, and are changed where they were before.
6. **Whose rights.** A schedule works with the rights of the person who saved it last, checked at each execution. If they lose them or leave, it pauses and says why.
7. **No circles.** A task made by a schedule never sets off an event schedule, and one schedule reacts to at most 60 events an hour.
8. **Days off** are the company's own list. Public holidays are offered from a public list, and a person confirms them.
9. **Nothing is emailed until someone chooses it**, for themselves or as a rule for the company. Emails name what happened and link to it. Names of documents or tasks can be part of that.
10. **What was read in Imboni first isn't emailed.**

## Known limits
See the table in [status](../status.md#schedules-and-notifications).

## Not in this module
Text messages, push messages to phones, invitations and invoices by email, and schedules in a person's own timezone.
