# Plan: Prompt 12, daily reports to the CEO

Source: `docs/prompts/16-daily-department-reports.md`.

## Reused
The engine, tool gateway, tasks and their conversations, KPIs, approvals, document search, the security list and authorised systems, notifications, and the chart of the performance page.

## Built
| Part | Where |
|---|---|
| Settings, facts, checks, reading, history, decisions | `modules/daily` |
| Who reports, starting, deadlines, missing ones | `modules/execution/rounds.py` |
| The AI's instructions and its two tools for submitting | `modules/execution/daily_work.py` |
| Tables, and which day is due | `supabase/migrations/20261231235500_daily_reports.sql` |
| Pages | `apps/web/src/components/daily-reports.tsx`, `daily-report-page.tsx` |

## Decisions
1. **A line for every department, before anyone writes.** So a missing report is a row with a reason, not something to notice by yourself.
2. **Imboni collects the facts, the AI writes about them.** Tasks in progress, outstanding tasks, KPIs, approvals and missing documents come straight from the records.
3. **Code refuses what the facts don't hold**: references that don't exist, activities without finished work, "verified" without proof, and figures in a verified line, headline or summary that no fact has.
4. **Reporting only looks and writes.** In that work the AI can't post, propose actions, start work or change records.
5. **CYRA writes first.** NEXUS starts when CYRA's report is there, or halfway through the time. Without it, NEXUS's report says so. NEXUS can't submit without a word on security.
6. **The Chief of Staff can only brief.** It has no tool for writing a department's report. Contradictions with the records are found by plain comparison, and shown even if the Chief of Staff fails.
7. **A yes to a recommendation carries nothing out.** It can become a task, whose sensitive steps ask for their own approval.
8. **The managers use the CEO's rights**, never more. The CEO is the company's first owner unless another person is chosen.
9. **A submitted report never changes.** The database refuses it. A late one is marked as late.
10. **No weekends**, also in the database. *Ask for reports now* on a weekend is about Friday.

## Not in this module
The weekly report on Sunday, holidays, reports by email, and reports written by people.
