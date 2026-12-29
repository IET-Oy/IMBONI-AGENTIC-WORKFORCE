# Plan: Prompt 4, AI Chief of Staff and agent collaboration

Source: `docs/prompts/04-chief-of-staff-and-collaboration.md`.

## Reused
Runs, the tool gateway, approvals, budgets, checkpoints and the engine process (prompt 3); tasks, so every piece of delegated work has one owner; the org chart, which decides whom the Chief may ask; documents, notifications and the audit log.

## New parts
| Part | Where | What it does |
|---|---|---|
| Records | `imboni/modules/coordination` | Initiatives, work items, dependencies, messages between AI employees, issues, executive reports, company objectives, settings, and what people can do with them |
| Coordinator | `imboni/modules/execution/coordinator.py` | Plain code, no AI: starts work when its dependencies are ready, notices failures and missed deadlines, calls the Chief when there is something to judge |
| Chief's tools | `imboni/modules/execution/lead.py` | Propose a plan, raise an issue, write the executive report, read progress |
| Wake-ups | `app.engine_claim_initiative()` and triggers | A finished run or a changed task wakes its initiative, so nothing is lost if an engine stops |

An **initiative** is one thing a person asked the Chief for. It has the conversation, and if the Chief needs departments, a plan, work items, issues and reports.

## Decisions
1. **The Chief proposes, a person starts.** A plan does nothing until the person who asked confirms exactly the version they saw. Only a Chief set to "controlled autonomous" may start its own plan, and then the work never has more freedom than the Chief.
2. **Code coordinates, the model judges.** Order, deadlines, timeouts, budgets and status come from records. The model splits up work, spots conflicts and writes.
3. **Whom the Chief can ask** is the company's org chart: AI employees that report to it or are its collaborators. It can't add anyone or change a permission.
4. **Each AI employee sees only its own assignment**, the results it depends on, and the documents named for it. It never sees the conversation with the CEO or other departments' work. The person sees all of this in the plan before starting it.
5. **Every hand-over is a structured message**: sender, recipient, company, parent task, type, instruction, context, deliverable, deadline, priority, data scope and status. It can't be edited afterwards.
6. **Teammates can ask each other** a question inside an initiative. The answer runs under the existing delegation rules: depth 2, no loops, shared budget, no more freedom than the asker.
7. **Limits:** items per initiative, planning rounds, hours per item, and a budget for the whole initiative. A company can change them.
8. **Problems become issues.** A blocked, failed, late or overdue item, a conflict or a risk is an issue with a clear next step for the CEO.
9. **The facts in a report come from records**: what was delivered, late, skipped and spent. The Chief's words are kept separate, and it must cover every item.
10. **The Chief is optional.** People still give work to any AI employee directly, with or without a Chief.
11. **Tasks of an initiative are private** to the person who asked and roles that may see all AI work.

## Not in this module
CRM, signatures, accounting and other outside systems. In the "customer project won" steps, ATLAS writes a record of the deal; it doesn't update a CRM.
