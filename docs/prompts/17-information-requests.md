# Prompt 13: AI information and document request management

Sent by the product owner on 31 December 2026.

Build a proactive system through which AI employees identify missing business information and request it from the appropriate company users.
Agents must not wait for the CEO to discover missing information.

## 1. Core workflow

Each agent must:

1. Identify information or documents required for its responsibilities.
2. Check authorised company records, integrations and uploaded files.
3. Verify whether the information exists and is current.
4. Identify missing, incomplete, outdated or unverified information.
5. Determine the responsible person or department.
6. Create an information request.
7. Send the request and track its deadline.
8. Send configured reminders.
9. Escalate overdue requests.
10. Validate received information.
11. Update relevant records where authorised.
12. Include unresolved requests in reports.

## 2. Request record

Every request must have: unique request ID, requesting agent and department, required information or document, reason and business purpose, responsible person, related task or business record, request frequency, due date, status, reminder history, uploaded evidence, validation result, completion history.

Statuses: never provided, requested, received, incomplete, outdated, requires verification, verified, overdue, rejected, cancelled.

## 3. Department requirements

Configure initial requirements as follows:

- FINN: customer invoices, supplier invoices, sales receipts, payment confirmations, purchase receipts, expense claims, bank statements or authorised transaction feeds, credit notes and supporting documents.
- HERA: employee records, employment contracts, onboarding information, attendance, leave, personnel changes, performance reviews and approved payroll inputs.
- ATLAS: customer enquiries, signed agreements, contact records, quotations, orders, contract status and payment or delivery confirmations.
- MAYA: campaign briefs, marketing budgets, brand guidelines, approved content, campaign results and audience information.
- ORION: operational activity, work completion, quality-control records, incidents, resource use and SOPs.
- PULSE: project progress, milestone evidence, approvals, expenditure, resources and risks.
- MERCURY: purchase requests, supplier quotations, purchase approvals, invoices, delivery notes and inventory records.
- ADA: correspondence, meeting decisions, minutes, internal requests and approved administrative documents.
- NEXUS/CYRA: IT asset register, software inventory, access requests, security policies, incident records, vulnerability and remediation records, backup and recovery evidence.
- JUSTUS: signed contracts, regulatory correspondence, compliance certificates, policy updates, legal notices and insurance documents.
- NOVA: research briefs, research data, publications, experiment records and technical documentation.
- SAGE: strategic objectives, business performance data, market information and management decisions.
- GRANT: company eligibility documents, funding requirements, project budgets, financial statements, application documents and reporting evidence.
- APOLLO: product requirements, specifications, customer feedback, roadmaps, release notes and quality records.
- TITAN: asset registers, maintenance records, facility inspections, equipment details and service contracts.
- AMARA: customer enquiries, support tickets, complaint records, service outcomes and customer feedback.

All requirements must be configurable. Avoid requesting documents that are already available, valid and verified.

## 4. Request frequency

Support daily, weekly, monthly, quarterly, event-based and custom frequencies.
Use the actual business need. For example, FINN may request invoice evidence daily when new transactions require supporting documents, but should not repeatedly ask for all receipts when no relevant transactions exist.

## 5. Reminders and escalation

Allow configurable reminders and escalation to department supervisors, responsible users or the CEO.
Users must be able to upload requested documents directly from a notification or request page.

## 6. Validation

Agents must not fabricate missing documents or mark unverified uploads as verified. Validation rules must be department-specific and allow human review when necessary.
Example: FINN identifies an expense without a receipt, requests that specific receipt, validates the upload and then updates the associated record if authorised.

## 7. Acceptance criteria

Demonstrate the full process from identifying a missing document through request, reminder, upload, validation, record update and reporting. Verify duplicate-request prevention and overdue escalation.
