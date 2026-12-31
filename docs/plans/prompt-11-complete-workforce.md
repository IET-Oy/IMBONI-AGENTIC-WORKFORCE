# Plan: Prompt 11, the complete AI workforce

Source: `docs/prompts/15-complete-ai-workforce.md`.

## Reused
The 18 templates and their wizard, the tool gateway, approvals, runs with checkpoints, tasks and their comments, document processing, KPIs and performance.

## What was missing
| Gap | Now |
|---|---|
| An AI employee had nowhere to keep its department's records | `modules/records`: lists with typed fields, 29 to start with, that a company can change |
| It couldn't ask for a file and wait for it | `modules/execution/requests.py` and the tool `documents.request` |
| People couldn't hold a conversation with it | Conversations, kept as a task and its comments |
| CYRA had no way to know what it may look at | `modules/governance/systems.py`: systems a person authorised, with an end date |
| Short job descriptions | `modules/workforce/default_agents.py`: responsibilities, knowledge, reports, escalation, tools, KPIs and notices for all 18 |

## Decisions
1. **Everyone starts "assisted".** What others see waits for a person until the company decides otherwise.
2. **A conversation is a task.** So rights, budgets, history and results are the ones that exist already.
3. **Records follow the department and the person.** An AI employee changes only its own department's lists, and never sees more than the person it works for. What it read there can't become a note for other people's work.
4. **Nobody approves what can't be saved.** Values are checked before a person is asked, and again when they are saved.
5. **Security work needs an authorised system.** Looking at a website means opening its first page from outside. Imboni doesn't scan or attack anything.
6. **JUSTUS's notice is added by code**, not left to the model.

## Not in this module
Accounting, payroll, recruitment, stock and ticket systems. The lists hold what people and AI employees write in them; they aren't connected to such systems.
