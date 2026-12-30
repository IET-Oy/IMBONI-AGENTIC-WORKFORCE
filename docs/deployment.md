# Test deployment

Status: **prepared, not deployed.** The backend image was built and all four services started from it against a local database. Nothing here has run on Render, Vercel or a hosted Supabase project yet.

| Part | Where | File |
| --- | --- | --- |
| Database, sign-in, files | A new Supabase project | `supabase/migrations` |
| Company API, platform API, AI engine, background jobs | Render | `render.yaml`, `services/backend/Dockerfile` |
| Company app, platform app | Two Vercel projects | `apps/web`, `apps/admin` |

The backend is an ordinary container image, so another container host works too: run the same four commands.

## Before starting

- **Region:** a Supabase project's region can't be changed later. `render.yaml` uses Frankfurt. If the database goes elsewhere, change all four `region` lines to the nearest Render region.
- **Vercel plan:** the Hobby plan is only for personal, non-commercial use ([terms](https://vercel.com/legal/terms)). This product needs a paid plan.
- **Render cost:** the two APIs can use the free plan, where they [sleep after 15 minutes](https://docs.render.com/free). The AI engine has to run all the time and has no free plan. Render shows the price before anything is created.
- **Supabase Free plan:** a project with little activity is [paused after about a week](https://supabase.com/docs/guides/platform/free-project-pausing).

## Steps

1. **Supabase project.** Create a new one, never an existing one. Apply every file in `supabase/migrations` in order (`supabase link`, then `supabase db push`).
2. **Sign-in settings**, in Supabase under Authentication:
   - Turn on email confirmation.
   - Set the site address to the company app's address. Allow `<company app>/**` and `<platform app>/**` as redirects. The addresses are known after step 5.
   - Connect an email provider. Without one, Supabase [only emails members of your Supabase organisation](https://supabase.com/docs/guides/auth/auth-smtp), a few times an hour.
3. **Database passwords.** Open `scripts/hosted-database-roles.sql`, fill in the two values at the top and run it in the SQL editor. It shows three connection addresses. They are secrets: paste them straight into Render.
4. **Render.** Create a Blueprint from this repository and the branch to deploy. It asks for:

   | Setting | Value |
   | --- | --- |
   | `SUPABASE_URL` | The project's address |
   | `SUPABASE_SECRET_KEY` | A secret key from Supabase, Project settings > API keys |
   | `DATABASE_URL`, `PLATFORM_DATABASE_URL`, `WORKER_DATABASE_URL` | From step 3 |
   | `WEB_ORIGIN`, `ADMIN_ORIGIN` | The two Vercel addresses, without a final slash |

   Render generates `IMBONI_ENCRYPTION_KEY`, which locks the AI keys that companies save. Copy it to a password manager: without it, those keys can't be read again.
5. **Vercel.** Create two projects from this repository, with root directories `apps/web` and `apps/admin`. Set the variables listed in each `.env.example`. `NEXT_PUBLIC_API_URL` is the address of the matching API on Render. These values are built into the pages, so a change needs a new deployment.
6. **Check.** `<api>/ready` answers on both APIs, and the platform app shows the engine and the background jobs as running.
7. **First administrator.** Sign up in the company app, then see [architecture](architecture.md#the-first-administrator).
8. **Close registration** in the platform app once your own accounts exist. The address is public.
9. **AI key.** In the company app, under AI settings > Providers, add your own key. Never send it by chat or email.

## Later versions

Render doesn't deploy by itself here (`autoDeploy: false`). Apply new migrations first, then deploy the backend, then the web apps.
