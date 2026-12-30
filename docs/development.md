# Run Imboni locally

You need Docker, Node 22 or later, [pnpm](https://pnpm.io/installation) and [uv](https://docs.astral.sh/uv/getting-started/installation/). To read scans and pictures, also install [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) with the languages you need. Without it, everything else works.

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

### Platform administration

It has its own API and app, each in its own terminal:

```bash
cd services/backend && uv run uvicorn --factory imboni.platform.main:create_platform_app --reload --port 8100
```

```bash
cd apps/admin && pnpm dev
```

Open <http://127.0.0.1:3100>. The platform app asks for a code from an authenticator app. To make yourself an administrator, first create an account in the company app, then run this with your email:

```bash
docker exec supabase_db_imboni-workforce psql -U postgres -c "select app.grant_platform_administrator('you@example.com')"
```

### AI work

The engine does the work of AI employees and runs workflows. Start it in its own terminal:

```bash
cd services/backend && uv run python -m imboni.engine
```

It needs a provider key: put one in `services/backend/.env` (see `.env.example`) or save it in the app under AI settings.

To try everything without a key or cost, start the stand-in:

```bash
cd services/backend && uv run python -m tests.stand_in 8200
```

Then set `IMBONI_AI_TEST_SERVER=http://127.0.0.1:8200` and `IMBONI_ANTHROPIC_API_KEY=simulated` in `services/backend/.env`, and restart the API and the engine. The app labels every answer as simulated.

To let workflows send without reaching anyone outside, also set `IMBONI_WEBHOOK_TEST_SERVER=http://127.0.0.1:8200`. Everything then goes to the stand-in, whatever address a connection has. For the services under Integrations, set `IMBONI_INTEGRATION_TEST_SERVER=http://127.0.0.1:8200/outside`. The stand-in accepts keys that start with `good-`, and the app registrations in `tests/outside.py`. Never set any test server in a deployment.

### Virus scanner

Without one, files are stored and marked as not checked. The stand-in finds only the harmless test virus: it listens one port above its own, so set `IMBONI_VIRUS_SCANNER=127.0.0.1:8201`. For the real one:

```bash
docker run -d --name imboni-scan -p 127.0.0.1:3310:3310 clamav/clamav:1.5
```

Then set `IMBONI_VIRUS_SCANNER=127.0.0.1:3310`. The tests that need the real one run with `TEST_CLAMAV=127.0.0.1:3310`.

### Background jobs

These expire old invitations and record daily usage. To run them once:

```bash
cd services/backend && uv run python -m imboni.worker --once
```

## Checks

| What | Where | Command |
|---|---|---|
| API and isolation tests | `services/backend` | `uv run --env-file .env.test pytest -n 4 --dist loadgroup -m "not serial"` |
| Tests that change platform settings | `services/backend` | `uv run --env-file .env.test pytest -m serial` |
| Style, types, module boundaries | `services/backend` | `uv run ruff check . && uv run mypy && uv run lint-imports` |
| Web types | anywhere | `pnpm -r typecheck` |
| Web style | anywhere | `pnpm --filter "./apps/*" lint` |
| Web unit tests | anywhere | `pnpm --filter @imboni/web test` |
| Many users and much work at once, about a minute | `services/backend` | `uv run --env-file .env.test python -m tests.load` |
| Browser tests | anywhere | `pnpm --filter "./apps/*" build && pnpm --filter @imboni/e2e test` |

Never run backend tests and browser tests at the same time. They share one database: the engine of one would do the work of the other, and the serial tests briefly close company registration and pause AI.

After changing either API, run `pnpm --filter @imboni/contracts generate`. After adding a migration, run `pnpm supabase migration up`.

## Adding a tenant table

1. Add `tenant_id uuid not null`, then enable and force row level security.
2. Add policies comparing `tenant_id` with `app.current_tenant_id()`.
3. Grant `imboni_api` only the operations it needs.
4. Grant `imboni_platform` and `imboni_worker` nothing.

Tests find every tenant table and every company route by themselves. They fail if a table lacks forced RLS or `tenant_id`, or if a route lets another company in.

## Deploying

Prepared, not yet done. See [deployment](deployment.md).
