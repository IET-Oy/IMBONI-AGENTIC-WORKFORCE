# Test deployment

Status: **only the database exists.** The Supabase project `imboni-ai-workforce-test` (Frankfurt, Free plan) holds the first eight migrations, up to prompt 7, with the same version numbers as the files here (compared with a local database on 30 December 2026: identical). The ninth (`20261231200000_billing_and_platform.sql`) still has to be added. It has no users, and the database roles have no passwords yet. Nothing has run on Render or Vercel.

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

## Connecting outside services

Companies can enter keys for HubSpot, Shopify, Stripe and REST APIs without any setup. For the others, IET registers Imboni once as an app at the service, and gives it this return address:

`<company app>/integrations/callback`

| Register at | Settings to add | Rights to ask for |
| --- | --- | --- |
| Google Cloud Console | `IMBONI_OAUTH_GOOGLE_CLIENT_ID`, `…_SECRET` | Read Gmail, read calendar events, read Drive file details |
| Microsoft Entra | `IMBONI_OAUTH_MICROSOFT_CLIENT_ID`, `…_SECRET` | Read mail, calendars, chats and files |
| Slack | `IMBONI_OAUTH_SLACK_CLIENT_ID`, `…_SECRET` | Read public channels |
| Salesforce, Intuit, Xero | `IMBONI_OAUTH_SALESFORCE_…`, `…_QUICKBOOKS_…`, `…_XERO_…` | Read access |

The exact rights are the `scopes` in `modules/integrations/connectors.py`. The window that starts a sign-in shows them too. Add both settings to **the company API and the engine** in Render: the engine renews the sign-ins. A service without them is shown as waiting for setup.

## Taking payments

Without this, companies pay by bank transfer and an administrator records it.

1. In the platform app, under Settings, fill in who sells, the bank details and the tax rate. Ask an accountant which tax applies to customers in other countries. A single company can get its own rate.
2. Under Plans, set the prices and mark the plans as for sale.
3. At Stripe, make a [sandbox](https://docs.stripe.com/sandboxes) for the test deployment, separate from the real account.
4. Create a [restricted key](https://docs.stripe.com/keys) that may only write Checkout Sessions. Add it to the company API in Render as `IMBONI_STRIPE_KEY`.
5. Add a webhook endpoint for `<company API>/v1/payments/stripe` with the events `checkout.session.completed`, `checkout.session.async_payment_succeeded` and `checkout.session.async_payment_failed`. Add its signing secret as `IMBONI_STRIPE_WEBHOOK_SECRET`. **It is required:** for online payments, this message is the only thing that marks an invoice as paid.
6. Pay one invoice with a test card and check that it turns into a receipt.
7. For real payments, repeat steps 4 and 5 in the real account. As extra protection, let only [Stripe's addresses](https://docs.stripe.com/ips) reach the webhook.

## Later versions

Render doesn't deploy by itself here (`autoDeploy: false`). Apply new migrations first, then deploy the backend, then the web apps.
