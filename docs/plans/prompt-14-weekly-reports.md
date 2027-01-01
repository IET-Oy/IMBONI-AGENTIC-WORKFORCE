# Plan: Prompt 14, the weekly reports

Source: `docs/prompts/18-weekly-executive-report.md`.

## Reused
The daily reports of Prompt 12: rounds, collecting facts, the checks on what may be written, the department's page and the comparison with the records. Also tasks, projects, KPIs, objectives, approvals, notifications and the cost limits for AI.

## Built
| Part | Where |
|---|---|
| Times, the executive report with its fixed sections, decisions and their state | `modules/daily/weeks.py` |
| What the Chief of Staff may write, and the ranking | `modules/daily/executive.py` |
| Moving a week on | `modules/execution/rounds.py` |
| What the CEO decides, and the work that follows | `modules/execution/decisions.py` |
| Tables, and which company is due | `supabase/migrations/20270102090000_weekly_reports.sql` |
| Pages | `apps/web/src/components/weekly-reports.tsx`, `decisions.tsx` |

## Decisions
1. **The cut-off is the time the week is opened**, 06:00 on Sunday by default. The next week starts exactly there, so Sunday is neither lost nor counted twice. Every report says where it stops. A company can choose Monday instead and have the whole Sunday.
2. **The times are kept.** If all departments are ready early, the Chief of Staff still starts at 07:00, and the report goes out at 08:00. A late one goes out as soon as it is there.
3. **Imboni builds the frame, the AI writes the words.** Plain code sets the 21 sections, counts the company's figures, lists pending approvals and puts the recommendations last.
4. **A missing department can't be passed over.** A report that leaves one out, writes about it or doesn't name the gap among the issues is refused. A report that comes later is shown as later and doesn't change the executive report.
5. **Evidence goes down to the record.** A department's word alone counts as unverified. Figures must be in what the line cites. What nobody has shown goes into the assumptions.
6. **The ranking is a fixed sum** of four ratings: urgency counts twice, then money, daily work and objectives. The ratings are the AI's, and the CEO sees them.
7. **Money needs a yes.** A recommendation on which money of weight depends can't say that no approval is needed.
8. **A yes carries nothing out.** It makes a task or a project. That work has the rights of the AI employee that does it and asks for its own approvals.
9. **The state of a decision comes from the task or project**, not from what the AI says. The department has to write about each decision every week, until its end has been reported once.
10. **Departments' own recommendations go to the Chief of Staff.** Those not taken up are listed for the CEO, so none gets lost.

## Not in this module
Reports by email, a PDF file (the page can be printed), public holidays, and comparing executive reports over months.
