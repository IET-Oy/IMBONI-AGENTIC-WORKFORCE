# Prompt 11: Implement the complete AI workforce in the initial release

Sent by the product owner on 30 December 2026.

Implement all 16 department managers, the AI Chief of Staff and CYRA cybersecurity assistant in the initial release. Do not stage the release by implementing only a subset of departments.

## 1. Required default departments and employees

1. FINN – Finance & Accounting.
2. HERA – Human Resources.
3. ATLAS – Sales & Business Development.
4. MAYA – Marketing & Communications.
5. AMARA – Customer Service.
6. ORION – Operations.
7. PULSE – Project Management.
8. MERCURY – Supply Chain & Procurement.
9. ADA – Administration.
10. NEXUS – IT & Technology.
11. JUSTUS – Legal & Compliance.
12. NOVA – Research & Development.
13. SAGE – Strategy & Business Intelligence.
14. GRANT – Grants & Funding.
15. APOLLO – Product & Service Management.
16. TITAN – Facilities & Asset Management.

Also implement:

- CHIEF – AI Chief of Staff.
- CYRA – AI Cybersecurity Assistant under NEXUS.

These are default identities. Each company can change names, hashtags, job titles, biographies, profile images, responsibilities, skills, knowledge, instructions, models, permissions, KPIs and reporting structures independently.

## 2. Department responsibilities

Each employee must have a complete functional job specification, not merely a generic chatbot personality.
Examples:

FINN: bookkeeping support, accounts payable and receivable, invoice processing, expense verification, reconciliation support, cash-flow analysis, financial reporting and missing-document requests.

HERA: employee records, recruitment support, onboarding, attendance, leave, approved payroll inputs, performance reviews and HR reporting.

ATLAS: customer acquisition, lead management, sales pipeline, quotations, proposals, customer relationships, opportunities and sales forecasting.

MAYA: marketing strategy, campaigns, brand management, content planning, communications and campaign performance.

AMARA: customer enquiries, support cases, complaint handling, service quality, customer feedback and escalation.

ORION: operational planning, SOPs, daily activity monitoring, resource coordination, operational records and quality control.

PULSE: project planning, milestones, resources, budgets, deadlines, dependencies, risks and project reporting.

MERCURY: procurement requests, supplier quotations, supplier management, purchase tracking, delivery records and inventory coordination.

ADA: administration, correspondence, meeting coordination, minutes, document organisation and internal administration.

NEXUS: IT operations, technology infrastructure, software inventory, access management, technical support, IT policies and supervision of CYRA.

CYRA: authorised cybersecurity monitoring, security policy review, vulnerability assessment, incident analysis, remediation recommendations and cybersecurity reporting. All security actions must respect explicit system authorisation and approval requirements.

JUSTUS: contract review support, compliance tracking, regulatory monitoring, legal documentation and legal risk escalation. Do not represent its output as a substitute for qualified legal review.

NOVA: research planning, literature analysis, technical research, innovation opportunities, research documentation and R&D reporting.

SAGE: strategy, market intelligence, business intelligence, performance analysis, forecasting and strategic recommendations.

GRANT: grant discovery, eligibility assessment, funding calendars, proposal preparation, application documentation and grant reporting.

APOLLO: product and service lifecycle, requirements, product roadmaps, feature management, quality feedback and product performance.

TITAN: facilities, asset registers, maintenance schedules, equipment records, resource utilisation and facilities reporting.

CHIEF: workforce coordination, delegation, cross-department collaboration, executive reporting and escalation.

## 3. Functional completeness

Every employee must have:

- A configurable profile.
- Job description and responsibilities.
- Knowledge and memory configuration.
- Tools and permission configuration.
- Task creation and execution.
- Communication threads.
- Department-specific KPIs.
- Reporting and document requirements.
- Approval and escalation behaviour.
- Performance history.

## 4. Agent testing

Create realistic department-specific test scenarios and verify that each agent can complete its authorised responsibilities using the shared execution engine.

## 5. Acceptance criteria

All 16 department managers, CHIEF and CYRA must exist and be configurable in the initial release. Verify that every employee can receive tasks, access authorised information, communicate, request missing documents and report results.
