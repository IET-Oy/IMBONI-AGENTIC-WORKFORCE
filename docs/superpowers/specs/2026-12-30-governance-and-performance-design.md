# Governance, approvals and performance: design

Status: built (prompt 7). See `docs/status.md` for what works.

## Intent

A company must be able to say how freely its AI employees may act, decide on exactly what they
want to do, prove afterwards what happened, and see how well the work goes, from real records.

Non-goals: carrying out payments, contracts or personnel decisions in outside systems (no such
connector exists), staff appraisal of people, and any combined "performance score".

## Approaches considered

**Autonomy.** (a) A setting on each tool in each profile: flexible, but nobody can see the
company's rules in one place. (b) A policy language: powerful, hard to check. (c) *Chosen:* one
table of ceilings. A rule names a company, department or AI employee, optionally a tool or an
action type, and the most independence allowed. The strictest matching rule wins. A rule can only
lower, so adding one is always safe.

**Tamper resistance.** (a) An outside write-once store: strongest, needs a paid service. (b) A
hash inside each row, written on insert: every write of a company would queue behind the last.
(c) *Chosen:* a separate chain of seals, written when the transaction commits. The log can't be
changed through the app; the database also refuses for its owner; and a changed or missing entry
breaks the chain. Someone with full control of the database could rebuild the whole chain, so an
owner can write down a check code and compare it later.

**KPIs.** (a) A new table: a second place for what profiles already hold. (b) *Chosen:* extend the
KPIs in the profiles with an optional measure and a number, which keeps their editor, permissions,
templates and change history. Results that Imboni can't measure are recorded by people, with a
source, in an append-only table.

## Autonomy

| Level | An action others can see (a task, a message, a workflow) |
|---|---|
| Advisory | Not carried out. It may propose. |
| Assisted | Prepared; a person confirms each one. |
| Approved autonomous | Carried out under a standing approval for that tool; otherwise a person confirms. |
| Controlled autonomous | Carried out within limits, except the categories that always need approval. |

- Effective level = the lowest of the profile, the department's ceiling and every matching rule,
  worked out again at the moment of each action. Passed-on work also keeps the limits of the work
  it came from.
- A standing approval names one AI employee and one tool, has a daily limit and an end date (90
  days at most), and stops counting when it is ended, when the tool changes, or when the person
  who gave it may no longer approve. It never covers a sensitive category.
- Money, contracts, personnel, security, accounts and live systems always need a person. No rule,
  role or standing approval removes that.

## Approvals

- Every request has an action type, a risk, a reason, evidence and an impact.
  - The risk has a floor for each action type. A model can raise it, never lower it.
  - Evidence is what Imboni saw the work read or make. The reason and impact of an AI employee are
    its own words, and labelled so.
- Sensitive actions: `actions.propose` lets an AI employee propose one of the seven sensitive
  kinds with its amount and particulars. Nothing in Imboni can carry these out yet, so after
  approval a person does it and records that. The same checks run again at that moment.
- Answers: approve, reject, or ask for changes. After "changes", a new request names the one it
  revises. Workflows only go on with yes or no.
- For each action type a company sets who decides (anyone with the right, only people whose right
  covers the whole company, or an owner), whether one or two people, and how long a request lasts.
- At the moment of use: approved, in time, not used, the same content, and enough approvers who
  still hold the authority the current rules ask for.

## Audit

Entries are added for tool calls, plans, results, and messages, next to the existing ones for
approvals, data, configuration and administration. Contents of messages are not copied: the entry
says who, where and when. Filters: person or AI, kind, action, text, dates. `audit.read` is needed.

## Performance

| Measure | How it is counted |
|---|---|
| Tasks completed | Tasks finished in the period |
| On time | Of those with a due date, finished by that date |
| Accepted first time | Of finished tasks that needed approval, never sent back |
| Rework | Of finished tasks, sent back or reopened at least once |
| Response time | Median time from creation until work started |
| Approval delay | Median time from request to decision |
| Failed AI work | Failed share of AI work that ended |
| AI cost | Estimated from list prices |
| Cost per completed task | AI cost of the period divided by tasks completed |

- Every figure comes with its count, its explanation and what is missing. Without data there is no
  figure, not a zero.
- Dashboards: company, department, AI employee. Period, comparison, chart, breakdown, KPIs,
  alerts that link to the record, and a searchable list behind each figure. The list needs the
  right to see that kind of record.
- KPIs are judged over their own current period, in the company's timezone.
