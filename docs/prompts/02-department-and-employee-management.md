# PROMPT 2: DEPARTMENT AND AI EMPLOYEE MANAGEMENT

> Supplied by the product owner on 2026-12-29. Wording is unchanged.

Build the complete department and AI employee management module.
1. Department management
Provide default departments:

1. Finance & Accounting.
2. Human Resources.
3. Sales & Business Development.
4. Marketing & Communications.
5. Customer Service.
6. Operations.
7. Project Management.
8. Supply Chain & Procurement.
9. Administration.
10. IT & Technology.
11. Legal & Compliance.
12. Research & Development.
13. Strategy & Business Intelligence.
14. Grants & Funding.
15. Product & Service Management.
16. Facilities & Asset Management.

Companies may rename, edit, add, deactivate, archive and reorganise departments. Each department must have a description, objectives, manager, KPIs, SOPs, knowledge sources and permissions.
2. Default AI employee templates
Create default templates:

* FINN – Finance & Accounting.
* HERA – Human Resources.
* ATLAS – Sales & Business Development.
* MAYA – Marketing & Communications.
* AMARA – Customer Service.
* ORION – Operations.
* PULSE – Project Management.
* MERCURY – Supply Chain & Procurement.
* ADA – Administration.
* NEXUS – IT & Technology.
* JUSTUS – Legal & Compliance.
* NOVA – Research & Development.
* SAGE – Strategy & Business Intelligence.
* GRANT – Grants & Funding.
* APOLLO – Product & Service Management.
* TITAN – Facilities & Asset Management.
* CYRA – AI Cybersecurity Assistant, reporting to NEXUS.
* CHIEF – AI Chief of Staff, coordinating the workforce.

These are default names. Every company can rename each employee and configure its identity independently.
3. Editable employee profiles
Each AI employee must have:

* Immutable employee ID.
* Editable display name and hashtag.
* Editable profile picture or generated/uploaded portrait.
* Job title and department.
* Biography and job description.
* Responsibilities and skills.
* Knowledge sources.
* System instructions and behavioural configuration.
* Model provider and model configuration.
* Tools and permissions.
* KPIs and performance targets.
* Reporting manager and organisational relationships.
* Employment status.
* Task, communication and performance history.

Create an employee profile page with editable sections and a change history.
4. Employee creation wizard
Create a guided wizard that allows a company to:

1. Select an existing template or create a new employee.
2. Define name, hashtag, job title and department.
3. Upload or generate a portrait.
4. Define biography, responsibilities and skills.
5. Add knowledge and instructions.
6. Select model and tools.
7. Configure permissions and autonomy.
8. Define KPIs and reporting relationships.
9. Preview and test the employee.
10. Save as draft or activate.

AI may help generate job descriptions, responsibilities, skills and instructions, but the company must be able to review and edit everything before activation.
5. Profile pictures and branding
Support image upload, replacement, cropping and removal. Where image generation is integrated, allow a company to generate professional portraits. Store images in tenant-scoped storage.
6. Templates and configuration
Allow companies to save customised agents as private templates, duplicate agents and restore default template configurations. Never overwrite another tenant's configuration.
7. Interactive interface
Build a searchable employee directory with department filters, status filters, profile previews, editable cards and responsive layouts.
8. Acceptance criteria
Demonstrate creating, renaming, editing, photographing/uploading, configuring, duplicating, activating and deactivating agents. Verify that changing a display name or hashtag does not break existing tasks or historical records.
