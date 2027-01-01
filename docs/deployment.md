# Test deployment

Status: **only the database exists.** The Supabase project `imboni-ai-workforce-test` (Frankfurt, Free plan) holds all eighteen migrations, up to the reporting centre, checked against the files on 1 January 2027. The nineteenth, `20270104090000_scheduler_and_notifications.sql`, **is not applied yet**. It has no users, and the database roles have no passwords yet. Nothing has run on Render or Vercel.

| Part | Where | File |
| --- | --- | --- |
| Database, sign-in, files | A new Supabase project | `supabase/migrations` |
| Company API, platform API, AI engine, background jobs | Render | `render.yaml`, `services/backend/Dockerfile` |
| Company app, platform app | Two Vercel projects | `apps/web`, `apps/admin` |

The backend is an ordinary container image, so another container host works too: run the same four commands.

## Before starting

- **Region:** a Supabase project's region can't be changed later. `render.yaml` uses Frankfurt. If the database goes elsewhere, change every `region` line to the nearest Render region.
- **Vercel plan:** the Hobby plan is only for personal, non-commercial use ([terms](https://vercel.com/legal/terms)). This product needs a paid plan.
- **Render cost:** the two APIs can use the free plan, where they [sleep after 15 minutes](https://docs.render.com/free). The AI engine has to run all the time and has no free plan. Render shows the price before anything is created.
- **Virus scanner:** `render.yaml` has a fifth service, `imboni-virus-scanner`, on the `standard` plan, because its list of viruses needs more than a gigabyte of memory. It costs money every month; Render shows the price first. To start without it, take the service and both `IMBONI_VIRUS_SCANNER` entries out of `render.yaml`: files are then marked as not checked.
- **Not checked yet:** whether a company API on Render's *free* plan may reach the scanner, which has only a private address. Render's pages couldn't be read from where this was written. If it can't, uploads fail with a clear message: use a paid plan for the company API.
- **Supabase Free plan:** a project with little activity is [paused after about a week](https://supabase.com/docs/guides/platform/free-project-pausing).

## Steps

1. **Supabase project.** Create a new one, never an existing one. Apply every file in `supabase/migrations` in order (`supabase link`, then `supabase db push`).
2. **Sign-in settings**, in Supabase under Authentication:
   - Turn on email confirmation. Set the shortest password to 10 characters, require a recent sign-in for changing it, and refuse leaked passwords if the plan offers it.
   - Set the site address to the company app's address. Allow `<company app>/**` and `<platform app>/**` as redirects. The addresses are known after step 5.
   - Under multi-factor, turn on authenticator apps (TOTP), both enrolling and verifying. Administrators can't get in without it.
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
6. **Check.** `<api>/ready` answers on both APIs, `<platform api>/status` answers 200, and the platform app shows the engine and the background jobs as running.
7. **First administrator.** Sign up in the company app, then see [architecture](architecture.md#the-first-administrator). Sign in to the platform app right away and set up the authenticator app: until then the password alone is enough to do it.
8. **Close registration** in the platform app once your own accounts exist. The address is public.
9. **AI key.** In the company app, under AI settings > Providers, add your own key. Never send it by chat or email.

10. **Virus scanner.** On the Health page the virus scanner has to be running. Then upload the [harmless test file](https://www.eicar.org/download-anti-malware-testfile/) under Documents: it has to be refused.
11. **Check the visitor's address.** `CLIENT_ADDRESS_HEADER` is set to the header that Render's front is known to use. Not tried yet: send more than 60 requests a minute with a false sign-in from one connection, and check that a second connection still gets in.
12. **Email for notifications.** In the company app, under Integrations, connect Resend with a key and a sender on a domain verified there. Test it: a real email has to arrive. Then switch it on under Notifications > Company.
12. **Backups and a watcher.** Set both up before the first customer: see [operations](operations.md).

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
3. In the Flutterwave dashboard, switch to test mode and copy the secret key of the version 3 interface (it starts with `FLWSECK_TEST`). Add it to the company API in Render as `IMBONI_FLUTTERWAVE_KEY`.
4. Under webhooks there, enter `<company API>/v1/payments/flutterwave` and a secret hash: a long random text that you make up (`openssl rand -hex 32`). Add the same text in Render as `IMBONI_FLUTTERWAVE_WEBHOOK_HASH`. **It is required.** Turn on retries for failed messages if the dashboard offers it.
5. Pay one invoice with a test card and check that it turns into a receipt. Try an amount with cents too, and each currency you want to sell in: which ones work depends on the Flutterwave account.
6. For real payments, do steps 3 and 4 again in live mode, after Flutterwave has approved the company's account.

Never send the secret key or hash by chat or email. See Flutterwave's pages on [its payment page](https://developer.flutterwave.com/v3.0/docs/flutterwave-standard-1) and [webhooks](https://developer.flutterwave.com/v3.0/docs/webhooks).

## Later versions

Render doesn't deploy by itself here (`autoDeploy: false`). The order is in [operations](operations.md#releasing-a-new-version).
