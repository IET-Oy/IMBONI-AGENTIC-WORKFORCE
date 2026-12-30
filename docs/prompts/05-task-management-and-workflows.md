# PROMPT 5: TASK MANAGEMENT AND WORKFLOW AUTOMATION

> Supplied by the product owner on 2026-12-30. Wording is unchanged.

Build a complete task management and workflow automation system for human users and AI employees.

## 1. Task management

Support:

- Task creation and assignment.
- AI and human task owners.
- Department and project association.
- Priority and due dates.
- Dependencies and subtasks.
- Attachments and deliverables.
- Comments and communication threads.
- Progress tracking.
- Approval requirements.
- Escalation and overdue handling.
- Task history and audit trail.

## 2. Workflow builder

Create an interactive visual workflow builder with drag-and-drop nodes.

Support nodes for:

- Start.
- Scheduled trigger.
- Event trigger.
- Condition.
- AI agent.
- Task creation.
- Agent delegation.
- Integration action.
- Human approval.
- Data transformation.
- Notification.
- Delay.
- End.

Allow users to connect nodes, configure conditions, validate workflows, save versions and activate or deactivate them.

## 3. Execution engine

Use background workers for long-running workflows. Implement durable execution, checkpoints, retries, idempotency, cancellation and recovery.

## 4. Agent integration

Allow workflows to invoke any authorised AI employee. Respect the employee's current configuration, permissions, model settings and approval rules.

## 5. Monitoring

Provide an interactive workflow dashboard showing execution status, failed steps, running workflows, completed runs, execution duration, costs and logs.

## 6. Acceptance criteria

Demonstrate building, validating, activating, executing, monitoring, pausing and recovering a multi-step workflow involving at least two agents and one human approval.
