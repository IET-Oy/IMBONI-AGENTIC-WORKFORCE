# Stage 1 plan: secure workspace

**Result:** a person can sign up, create a company, invite colleagues and manage their roles, with tenant isolation proven by tests.

| Step | Delivers | Checked by |
|---|---|---|
| 1. Database | `app` schema, restricted `imboni_api` role, RLS, functions for creating a workspace and accepting an invitation | Isolation tests on real PostgreSQL |
| 2. Backend | Token verification, tenant context, roles, seat limit, audit log, OpenAPI contract | API tests against real Supabase Auth |
| 3. Web | Sign-up and sign-in, onboarding, overview, members, audit log, settings | Type check, lint, component tests |
| 4. End to end | Two companies, an invitation, a role change; three screen sizes | Playwright and axe |
| 5. Delivery | CI, setup guide, status page | CI definition run locally |

## Decisions

- Tables live in the `app` schema, which Supabase's public Data API does not expose.
- Creating a workspace and accepting an invitation happen before a tenant context exists. Each is one audited database function instead of a broad table permission.
- Roles are fixed for now: owner, admin, manager, member, viewer. Company-defined permissions come with governance in stage 4.
- A workspace always keeps at least one active owner.
- Pending invitations reserve a seat, so the user limit cannot be exceeded by inviting in bulk.
- No email provider is configured, so the inviter gets a link to share and the screen says so.

## Not in this stage

Departments, agents, AI execution, payment, and the platform administration app.
