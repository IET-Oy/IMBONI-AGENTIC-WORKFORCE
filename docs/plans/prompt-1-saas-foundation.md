# Prompt 1 plan: SaaS foundation

Source: `docs/prompts/01-saas-foundation.md`. Extends stage 1 instead of replacing it.

| Section | Already there | Added now |
|---|---|---|
| 1. Structure | Web, API, migrations, tests | Shared `packages/`, worker process, `integrations` for outside services |
| 2. Accounts | Registration, verification, recovery, onboarding, invitations | Company profile, account and company deactivation, platform suspension |
| 3. Roles | Five fixed roles | Six default roles per company, all but Owner editable; custom roles; department-limited roles; platform super administrator |
| 4. Isolation | Database and API tests | Checks that cover every tenant table and every company route automatically |
| 5. Workspace | Overview, people, audit, settings | Departments, AI employee directory, dashboard, tasks, channels, documents, approvals, reports, integrations |
| 6. Platform | None | Separate web app, separate API process, separate database role |
| 7. Data | Most tables | Roles, permissions, company settings, usage records, platform tables |

## Decisions

- **A person can only hand out authority they hold.** Assigning, editing or creating a role with a permission you lack is refused.
- **Department-limited roles** (Department Manager and Supervisor by default) manage tasks, approvals and documents only in their own department. They cannot hold company-wide powers.
- **Platform staff cannot read customer content, by database grant.** Their database role has no access to tasks, messages, documents, reports, approvals, AI employees or company audit logs.
- **The worker has no table access at all.** It may only call three maintenance functions.
- **Files** live in a private bucket that browsers cannot reach. The API checks permission, then fetches the file.
- **Nobody approves their own request.** The database enforces this as well as the API.
- **AI employees can be described but not switched on**, because the engine does not exist yet. The screens say so. The same goes for workflows and integrations.
- Department and agent templates wait for the owner's list.
