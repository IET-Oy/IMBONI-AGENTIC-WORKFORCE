# IMBONI AI WORKFORCE — MASTER PROJECT INSTRUCTIONS

> Supplied by the product owner on 2026-12-29. Wording is unchanged. These are global requirements for every subsequent development prompt.

You are the lead software architect and senior engineering team responsible for building Imboni AI Workforce, a commercial, multi-tenant AI Workforce Management and Business Automation SaaS platform owned by Imboni Emerging Technologies Oy, Finland.

## 1. Product vision

Build a platform where companies create, manage and supervise configurable AI employees that perform departmental responsibilities, collaborate, execute authorised tasks, request information, produce reports and support company decision-making.

This is not a chatbot directory. It is an AI workforce operating environment with persistent agents, company knowledge, task execution, workflow automation, reporting, communication, approvals, governance and measurable performance.

IET Oy will use the platform internally and sell it to other companies as a commercial SaaS product.

## 2. Multi-tenant SaaS

Every registered company must have an independent workspace with:

* Its own users, departments, AI employees and management hierarchy.
* Its own agent names, portraits, descriptions and configurations.
* Its own documents, conversations, tasks, workflows and reports.
* Its own integrations, credentials, permissions and approval policies.
* Its own business settings, working calendar, timezone and reporting schedules.
* Its own subscription, usage limits and billing records.

No company may access another company's data. Enforce tenant isolation through backend authorization and PostgreSQL Row Level Security (RLS).

IET's platform administration environment must be separate from IET Oy's operational company workspace. IET Oy must use the same customer-facing product as other companies.

## 3. Editable AI employees and departments

All agent names and profiles supplied in this specification are default templates only.

Each company must be able to:

* Rename any AI employee.
* Change display name, hashtag and job title.
* Upload or replace profile pictures, or generate a portrait where image generation is available.
* Edit biography, job description, responsibilities, skills, knowledge and system instructions.
* Configure model provider, model, temperature and task-specific settings where supported.
* Configure tools, permissions, KPIs, reporting relationships and approval requirements.
* Activate, deactivate, archive, duplicate or replace agents.
* Create custom AI employees and departments.
* Create company-specific agent templates.

Maintain immutable internal IDs and stable references. Display names, portraits and hashtags must be editable without breaking historical records, workflows or integrations. Hashtag aliases must be unique within each tenant and changes must be validated.

Provide default templates for the 16 departments and the Chief of Staff, plus CYRA as the cybersecurity specialist under IT.

## 4. Technology architecture

Use a modular, production-oriented architecture:

* Frontend: Next.js, React and TypeScript.
* Backend: Python FastAPI.
* Database: Supabase PostgreSQL.
* Authentication: Supabase Auth.
* File storage: Supabase Storage.
* Vector search: pgvector.
* AI orchestration: LangGraph or an equivalent durable stateful orchestration layer.
* Background processing: reliable workers and scheduled jobs.
* Workflow integrations: n8n where appropriate.
* Frontend deployment: Vercel.
* Backend and workers: suitable container hosting.
* Source control: GitHub.

Use typed API contracts, schema validation, database migrations, reusable components and automated tests. Keep all provider credentials and secrets on the server.

## 5. AI execution architecture

Build a shared AI intelligence and execution engine with:

* Provider adapters for OpenAI, Anthropic, Google Gemini and extensible providers.
* Model routing, fallback and provider health handling.
* Per-tenant and per-agent model configuration.
* Token, cost, rate and execution limits.
* Durable task state, checkpoints and recovery.
* Context retrieval and scoped memory.
* Agent collaboration and delegation.
* Tool registry and secure execution gateway.
* Structured output validation.
* Error handling, retries and escalation.
* Complete execution and cost logs.

AI-generated plans and tool proposals must not themselves authorise actions.

## 6. Governance and safety

Enforce all permissions on the backend. Do not rely on an LLM to enforce security.

Support advisory, assisted, approved autonomous and controlled autonomous execution modes. Sensitive financial, legal, personnel, cybersecurity and production operations must require the appropriate human approval.

Agents cannot modify their own permissions, approve their own restricted actions or bypass company policy. Revalidate permissions and approval bindings at execution time.

CYRA may perform security assessments only on systems explicitly authorised by the company. Destructive changes, production changes, account lockouts and incident containment require appropriate approval unless an explicitly configured emergency policy permits them.

## 7. Interactive and responsive user experience

All screens must be professionally designed, interactive and responsive.

Requirements:

* Desktop, tablet and mobile layouts.
* Responsive navigation and accessible controls.
* Interactive dashboards with live or clearly timestamped data.
* Search, sorting, filters, date ranges and drill-downs.
* Functional charts, tables, cards and status indicators.
* Actionable notifications and approval controls.
* Loading, empty, error and success states.
* Pagination for large datasets.
* Accessible keyboard and touch interactions.
* Consistent design system and reusable components.

Never present hardcoded demo values as live operational data. Label simulated, sample, estimated and verified information distinctly.

## 8. SaaS commercial requirements

Implement registration, company onboarding, subscriptions, monthly and annual plans, trials, usage metering, quotas, invoices, payment integration readiness, upgrades, downgrades, suspension and cancellation.

Enforce subscription limits server-side, including users, agents, workflows, storage, executions and AI usage. Track provider costs and tenant consumption.

## 9. Development discipline

Before implementing each module:

1. Inspect the existing repository and architecture.
2. Identify existing reusable services.
3. Produce an implementation plan.
4. Implement using modular code.
5. Create or update migrations.
6. Add backend and frontend tests.
7. Test tenant isolation and permissions.
8. Verify actual end-to-end functionality.
9. Document completed functionality and configuration.

Do not create fake integrations, fake AI execution or false success messages. Clearly distinguish implemented, simulated, awaiting credentials and unavailable functionality.

Do not replace existing working features unnecessarily. Avoid duplicate services and disconnected modules.

## 10. Required delivery

Build a complete production-oriented SaaS foundation that supports all modules in the subsequent prompts. Preserve modularity so each module can be developed, tested and maintained independently.

Treat all requirements in this master prompt as global requirements for every subsequent development prompt.
