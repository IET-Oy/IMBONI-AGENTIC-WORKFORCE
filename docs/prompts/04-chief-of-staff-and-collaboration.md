# PROMPT 4: AI CHIEF OF STAFF AND AGENT COLLABORATION

> Supplied by the product owner on 2026-12-29. Wording is unchanged.

Build the AI Chief of Staff and inter-agent collaboration system.

1. Chief of Staff role

The Chief of Staff is the central workforce coordinator. It receives company objectives, interprets requests, identifies relevant departments, delegates work, coordinates execution, monitors progress, escalates problems and consolidates deliverables for the human CEO.

It must not become a mandatory intermediary for every direct communication between the CEO and a department manager.

2. Core capabilities

The Chief of Staff must:

- Understand company objectives and priorities.
- Break complex requests into tasks.
- Select relevant agents.
- Delegate work with clear instructions and deadlines.
- Identify dependencies.
- Coordinate parallel and sequential tasks.
- Monitor progress and missed deadlines.
- Request clarification when necessary.
- Identify conflicts between departmental findings.
- Escalate risks and decisions to the CEO.
- Produce consolidated executive reports.

3. Agent-to-agent communication

Create a structured communication protocol with:

- Sender and recipient agent IDs.
- Tenant ID.
- Parent task ID.
- Message type.
- Instruction and context.
- Expected deliverable.
- Deadline and priority.
- Permissions and approved data scope.
- Status and communication history.

Agents must not freely access all other agents' conversations or knowledge. Share only the context required for authorised work.

4. Example cross-department workflow

When ATLAS wins a customer project:

- ATLAS records the opportunity and signed agreement.
- JUSTUS reviews contractual requirements.
- PULSE creates milestones and project plans.
- FINN prepares the financial plan.
- HERA identifies staffing requirements.
- MERCURY identifies procurement requirements.
- ORION coordinates operational execution.
- SAGE monitors performance and business implications.
- The Chief of Staff consolidates progress for the CEO.

5. Delegation controls

Implement delegation depth limits, recursion prevention, timeouts, budget limits, escalation and task ownership.

The Chief of Staff cannot grant agents additional permissions or bypass company approval policies.

6. CEO interface

Provide a Chief of Staff conversation interface, task delegation history, active coordination overview, unresolved issues and executive summaries.

7. Acceptance criteria

Demonstrate a multi-department project from initial CEO instruction through delegation, execution, inter-agent communication, consolidated reporting and final CEO review.
