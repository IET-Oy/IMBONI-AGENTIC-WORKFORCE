# Architecture

What is built, and the rules that keep it safe. For the full plan, see the [platform design](superpowers/specs/2026-12-29-platform-foundation-design.md).

```mermaid
flowchart LR
  C[Company app<br/>apps/web] --> CA[Company API]
  P[Platform administration<br/>apps/admin] --> PA[Platform API]
  W[Worker]
  CA -- imboni_api --> DB[(PostgreSQL<br/>row level security)]
  PA -- imboni_platform --> DB
  W -- imboni_worker --> DB
  CA --> S[Private file storage]
  C & P -. sign-in only .-> AUTH[Supabase Auth]
```

## Folders

| Folder | Contents |
|---|---|
| `apps/web`, `apps/admin` | The two web apps. Separate addresses, sign-ins and APIs |
| `packages/ui` | Shared components, theme and sign-in |
| `packages/contracts` | Both API contracts and their TypeScript types, generated from the backend |
| `services/backend/imboni/modules` | Company features, one folder each |
| `services/backend/imboni/platform` | Platform API |
| `services/backend/imboni/worker.py` | Background jobs |
| `services/backend/imboni/ai` | Reserved for the AI engine. Empty |
| `services/backend/imboni/adapters` | Outside services. Only file storage so far |
| `supabase/migrations` | Database schema, permissions and policies |
| `e2e` | Browser tests across both apps |

The two APIs and the worker are one codebase and one container image, started with different commands. A check in CI stops platform and worker code from importing company features.

## How a company request is authorised

1. The API verifies the sign-in token and that the account is active.
2. It looks up the person's membership and role in that company. No membership gives "not found", so nobody learns that a company exists.
3. It checks the permission for the action, and the department where the role is limited to one.
4. It opens a transaction that names the person and company. The database then shows and accepts only that company's rows, even if a query forgets to filter.

Permissions are read on every request, so a changed role applies immediately. The apps hide buttons people can't use, but that is only for convenience.

## Platform administration

Administrators see registration details, owners' names and emails, plans and usage totals. Their database role has no access to tasks, messages, documents, reports, approvals or AI employees, so a mistake in the platform API can't reveal them. Being an administrator gives no access to any company. IET Oy's own workspace is an ordinary company in the company app.

Suspending a company makes it read-only. The reason appears in both the platform audit log and the company's own.

## The first administrator

They create an ordinary account in the company app. Then the database owner runs this in the SQL editor:

```sql
select app.grant_platform_administrator('person@example.com');
```

No API can do this. Administrators can add others from then on.
