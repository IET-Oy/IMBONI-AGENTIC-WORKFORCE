# Plan: Prompt 15, the executive reporting centre

Source: `docs/prompts/19-executive-reporting-centre.md`.

## Reused
The daily and weekly reports, their evidence and decisions, requests for information, approvals, KPIs, tasks, projects, records and the saved versions of AI employees. The centre reads them. It has no tables of its own.

## Built
| Part | Where |
|---|---|
| First page | `modules/centre/overview.py` |
| Charts and the records behind them | `modules/centre/analytics.py` |
| Archive, who wrote a report, comparison, linked records | `modules/centre/archive.py` |
| Filters for recommendations | `modules/daily/weeks.py` (`tracked`) |
| When a project was completed | `supabase/migrations/20270103090000_reporting_centre.sql` |
| Pages | `apps/web/src/components/centre.tsx`, `centre-analytics.tsx`, `centre-archive.tsx`, `report-reader.tsx`, `evidence.tsx` |

## Decisions
1. **One query per chart.** It gives a row per record. The chart counts the rows and a click lists them, so a bar and its records can't disagree. A test compares every bar with its list.
2. **Nothing is shown twice.** Risks, KPIs and handed-in reports come from the daily or from the weekly reports, as chosen, never from both at once.
3. **Money comes from the company's own lists** of invoices, bills and expenses. Currencies are never added up. Entries that can't be counted are mentioned. Without entries, the page says that there is no data.
4. **The past isn't rebuilt.** Submitted reports and versions of AI employees can't be changed in the database, and each run notes its version and model. The archive shows those, next to what the AI employee is called now.
5. **Two reports stand side by side.** The figures are those that Imboni counted when each was written. The texts are shown next to each other, and nobody claims that they agree. KPIs are matched by ID, so a new name doesn't separate them.
6. **The reader is the existing report page**, daily, weekly and executive, now with a list of sections, evidence that opens, linked records and the comparison. There is no second reader.
7. **Everyone sees what their role allows.** A department manager gets one department. A chart whose records a role can't open is named but not shown. Someone limited to a department without having one sees nothing.
8. **Carried out** is dated from the project, the task or the person who closed it. The completion time of projects wasn't kept before, so the database now notes it.

## Known limits
Outstanding tasks in the past are worked out from when they were created and finished. Cancelled tasks aren't in it, and due dates are those of today. KPI figures can be compared from this version on, because earlier reports kept them only as text.

## Not in this module
Exporting charts or the archive, reports by email, and a forecast.
