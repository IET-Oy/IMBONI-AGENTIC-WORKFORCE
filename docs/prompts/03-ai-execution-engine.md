# PROMPT 3: AI INTELLIGENCE AND EXECUTION ENGINE

> Supplied by the product owner on 2026-12-29. Wording is unchanged.

Develop the shared AI intelligence and execution engine powering all AI employees.
1. AI provider management
Create provider adapters for:

* OpenAI.
* Anthropic.
* Google Gemini.
* Additional providers through an extensible adapter architecture.

Allow company administrators to configure authorised providers and API credentials securely. Never expose API keys in the browser.
2. Model routing
Implement model selection based on:

* Agent configuration.
* Task category and complexity.
* Required capabilities.
* Cost limits.
* Provider availability.
* Company subscription and policy.
* Fallback rules.

Record the model and provider used for each execution.
3. Agent execution
Implement a shared execution engine that:

1. Receives an authorised task.
2. Loads the correct agent configuration.
3. Retrieves permitted context and knowledge.
4. Creates a structured execution plan.
5. Identifies required tools and approvals.
6. Executes permitted steps.
7. Validates outputs.
8. Records results and costs.
9. Updates task status.
10. Communicates results to the requester.

4. Durable orchestration
Use LangGraph or equivalent durable orchestration for multi-step execution, agent collaboration, checkpointing, recovery and resumable tasks.
Support timeouts, retries, cancellation, failure recovery and escalation.
5. Memory
Support distinct memory scopes:

* Conversation memory.
* Task memory.
* Agent operational memory.
* Department knowledge.
* Company knowledge.

Respect tenant, user, agent and document permissions during retrieval. Do not allow one agent to retrieve restricted information merely because it exists in the same company.
6. Tool execution gateway
Build a secure registry of available tools and a server-side execution gateway.
Every tool must define:

* Tool identity and description.
* Input/output schema.
* Allowed agents.
* Tenant scope.
* Required permissions.
* Risk classification.
* Approval requirements.
* Execution timeout and retry rules.
* Audit requirements.

The backend must independently validate every proposed operation.
7. Cost and usage controls
Track tokens, model costs, executions, failures and provider usage by tenant, agent, department and task. Enforce configurable budgets and limits.
8. Observability
Provide execution traces, error logs, provider health, latency, cost and task status. Distinguish actual execution results from model-generated suggestions.
9. Acceptance criteria
Demonstrate an agent receiving a task, retrieving authorised knowledge, selecting a model, using an authorised tool, handling an approval, recovering from a failure and producing a verifiable result with execution and cost records.
