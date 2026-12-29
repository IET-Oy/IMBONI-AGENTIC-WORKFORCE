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

## AI employees

- **Identity.** Tasks, messages, history and reporting lines refer to `agents.id`, which can't be updated. The name, hashtag and picture are ordinary fields. Every hashtag an AI employee has had stays reserved for it in `agent_hashtags`, so old mentions keep working and nobody else can take one.
- **History.** Every change to a profile adds a row to `agent_versions` in the same transaction. The API role can add and read rows, not change or delete them. Restoring an old version adds a new one.
- **Simultaneous edits.** A save names the version it started from (`version` for AI employees, `updated_at` for departments). If someone saved in between, the API answers 409 `changed_meanwhile`.
- **Limits.** The effective limits are the stricter of the profile and its department, worked out by the server. Five approval categories (financial, legal, personnel, cybersecurity, production) are always on. Nothing runs tools yet, so the engine must apply these limits again at the moment of execution.
- **Templates.** The 18 defaults are code (`modules/workforce/defaults.py`). Private templates are tenant rows. Both are copied when used, so a later change never reaches an existing AI employee.
- **Pictures.** Decoded, turned upright, cropped to 512 px and re-encoded, which drops hidden details such as location. They sit in a private bucket under the tenant's id and are served by the API after the usual checks.
- **AI requests.** `imboni/ai/providers.py` is the only code that talks to a provider. Writing help and tests save nothing to a profile and send no tools. Each request is recorded in `ai_requests` before it is sent, and a company can make 100 a day. If Claude declines a request, Anthropic's own fallback may answer with another Claude model; the answer names the model that wrote it.
