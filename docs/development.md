# Run Imboni locally

You need Docker, Node 22 or later, [pnpm](https://pnpm.io/installation) and [uv](https://docs.astral.sh/uv/getting-started/installation/).

## First time

```bash
pnpm install
```

```bash
pnpm supabase start
```

```bash
./scripts/local-env.sh
```

## Every day

Start the API:

```bash
cd services/backend && uv run uvicorn --factory imboni.main:create_app --reload
```

In a second terminal, start the web app:

```bash
cd apps/web && pnpm dev
```

Open <http://127.0.0.1:3000>. Use that address rather than `localhost`, because the API accepts only one web address. Emails such as sign-up confirmations are caught locally at <http://127.0.0.1:54324>.

## Checks

| What | Where | Command |
|---|---|---|
| API and isolation tests | `services/backend` | `uv run --env-file .env.test pytest` |
| Style, types, module boundaries | `services/backend` | `uv run ruff check . && uv run mypy && uv run lint-imports` |
| Web unit tests | `apps/web` | `pnpm test` |
| Web style and types | `apps/web` | `pnpm lint && pnpm typecheck` |
| Browser tests | `apps/web` | `pnpm build && pnpm test:e2e` |

After changing the API, run `pnpm api:types` in `apps/web`. After adding a migration, run `pnpm supabase migration up`.

## Adding a tenant table

1. Add `tenant_id uuid not null`, then enable and force row level security.
2. Add policies comparing `tenant_id` with `app.current_tenant_id()`.
3. Grant `imboni_api` only the operations it needs.
4. Add the table to `test_database_shows_only_the_current_tenant`.

A test fails if a table is missing forced RLS or `tenant_id`.

## Deploying

Not yet done. It needs:

1. **Supabase project:** apply migrations with `supabase db push`. Turn on email confirmation, set the site address, allow `<web address>/**` as a redirect, and connect an email provider.
2. **Database role:** in the SQL editor, run `alter role imboni_api password '<strong password>'`. Use that role in `DATABASE_URL`. The API refuses to start with a role that bypasses row level security.
3. **API host:** build `services/backend/Dockerfile` and set the variables in `.env.example`.
4. **Vercel:** set the project root to `apps/web` and set the variables in its `.env.example`.
