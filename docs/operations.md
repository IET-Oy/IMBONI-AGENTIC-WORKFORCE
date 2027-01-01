# Running Imboni

For whoever keeps Imboni running. Setting it up the first time is in [deployment](deployment.md). What is proven and what isn't is in the [readiness report](production-readiness.md).

**Nothing is deployed yet.** The commands here were tried on local copies, not on the hosted services.

## What runs

| Process | Command | If it stops |
|---|---|---|
| Company API | `uvicorn --factory imboni.main:create_app` | The company app shows errors. Nothing is lost |
| Platform API | `uvicorn --factory imboni.platform.main:create_platform_app` | Only platform administration is down |
| Engine | `python -m imboni.engine` | AI work, workflows and reading of files wait. They go on from the last saved step |
| Virus scanner | the image `clamav/clamav` | New files are refused until it is back. It needs a few minutes to start |
| Background jobs | `python -m imboni.worker --once`, every five minutes | Renewals, usage and cleaning are late. They catch up |

All of them can restart at any time. You can run several of each. The limits against misuse count per process, so two company APIs allow twice as many requests.

## Settings

Give each process only what it needs. Everything marked *secret* goes straight into the host's settings, never into chat, email or the repository.

| Setting | Used by | What it is |
|---|---|---|
| `SUPABASE_URL` | both APIs, engine | The project's address |
| `DATABASE_URL` | company API, engine | *Secret.* Connection of the role `imboni_api` |
| `PLATFORM_DATABASE_URL` | platform API | *Secret.* Connection of `imboni_platform` |
| `WORKER_DATABASE_URL` | engine, jobs | *Secret.* Connection of `imboni_worker` |
| `SUPABASE_SECRET_KEY` | company API, engine | *Secret.* Opens the file storage. Never for the platform API |
| `IMBONI_ENCRYPTION_KEY` | company API, engine | *Secret.* Locks the keys that companies save. The same in both |
| `IMBONI_ANTHROPIC_API_KEY`, `…_OPENAI_…`, `…_GOOGLE_…` | company API, engine | *Secret, optional.* Imboni's own AI keys |
| `IMBONI_OAUTH_…_CLIENT_ID`, `…_CLIENT_SECRET` | company API, engine | *Secret, optional.* Imboni's registration at each outside service |
| `IMBONI_VIRUS_SCANNER` | company API, engine | *Optional.* Host and port of the scanner. Without it, files are stored and marked as not checked. It has no password, so it must only be reachable from inside |
| `IMBONI_FLUTTERWAVE_KEY`, `…_WEBHOOK_HASH` | company API | *Secret, optional.* Online payment |
| `WEB_ORIGIN`, `ADMIN_ORIGIN` | company API and engine, platform API | The only web address that may call the API |
| `DB_POOL_SIZE` | both APIs | Database connections of one process |
| `ENGINE_WORKERS` | engine | AI runs at the same time |
| `RATE_LIMIT_SIGN_IN`, `RATE_LIMIT_ADDRESS`, `RATE_LIMIT_REFUSED` | both APIs | Requests a minute from one sign-in, one address, and refused sign-ins from one address |
| `CLIENT_ADDRESS_HEADER` | both APIs | The header with the visitor's address. Without it, everyone behind the host counts as one address |
| `NEXT_PUBLIC_…` | web apps | Public values, built into the pages. Never a secret |

Settings ending in `_TEST_SERVER` replace real services with a stand-in. Never set one in production.

## Releasing a new version

1. CI is green on the commit.
2. Make a backup if the release has a migration.
3. Apply the migrations: `pnpm supabase db push`. Each runs in full or not at all. The running version has to work with the new tables, so a migration adds first; removing comes in a later release.
4. Deploy the APIs, engine and jobs in Render, then the web apps in Vercel.
5. Check `<platform API>/status`, the Health page, and one real sign-in.

**Going back:** deploy the version before in Render and Vercel. Don't undo a migration by hand: write a new one that puts things right.

## Watching over it

- **From outside.** Let a monitoring service call `<company API>/ready` and `<platform API>/status` every minute and alert a person. `/status` answers 503 when the engine or the background jobs have stopped. **No such service is set up yet, so nobody would be told at night.**
- **Health page** in platform administration: every service, requests, failures, answer time, scheduled jobs, AI services, waiting work, the database and what each process uses. Measurements arrive every 15 seconds and are kept for 30 days.
- **Logs.** One JSON line for each request and event, in Render's log. Every answer carries a reference (`X-Request-ID`), and the app shows it when something fails. Search the logs for it. Logs hold no names, texts, keys or tokens.

| What you see | What to do |
|---|---|
| Answer time over 1 second for ten minutes | Look at *Requests waiting* under Running now. If some wait, add a second API process. If the database is busy, see its slow queries in Supabase |
| *AI work in line* grows | Check the AI service on the same page. If it is well, raise `ENGINE_WORKERS` or add an engine |
| *Database connections* near the limit | Lower `DB_POOL_SIZE` or move to a larger database |
| *Read from memory* under 99% for a day | Larger database |
| *Virus scanner* isn't running | Restart it and look at its memory. Uploads fail until then. Don't switch the check off to get around it |
| A company's audit log says a virus was refused or found | Tell the company who uploaded it, so that they check that computer. The file was not stored, or can't be opened any more |
| *Scheduled work in line* or *Notification emails in line* grows | Check that the engine runs. The company sees the reason for each on its pages Schedules and Notifications |
| A job *fails* | Its name and error are on the page. All jobs are safe to run again |

**How much it carries.** On a computer with four processor cores, one company API answered about 230 requests a second. With 60 people using the app at once, half of the answers took 13 ms and 95 of 100 took under 120 ms. The hosted machines are smaller and further from the database, so measure there: `python -m tests.load`.

## Backups

Supabase's Free plan has no backups. Its paid plans make one a day, and point-in-time recovery costs extra. **They hold the database, not the stored files**, so Imboni has its own, which holds both.

```bash
scripts/backup.sh /safe/place
```

It needs `BACKUP_DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY` and `BACKUP_PASSPHRASE`. The file is encrypted.

- Run it every night on a computer or service that IET controls, and keep the files at another provider than Supabase. **This isn't scheduled yet.**
- Keep 7 daily, 4 weekly and 12 monthly backups, and tell customers so: deleted data stays in backups for that long.
- Keep `BACKUP_PASSPHRASE` and `IMBONI_ENCRYPTION_KEY` in a password manager that two people can open. Neither is in the backup, and nobody can replace them.

Test a backup every month. It is restored into a copy, compared and deleted again:

```bash
scripts/check-backup.sh /safe/place/imboni-….backup
```

With a nightly backup, up to a day of work can be lost. If that is too much, buy point-in-time recovery.

## Recovering from a disaster

**One company changed or deleted something by mistake.** Profiles, documents and workflows keep older versions in the app. For anything else, restore a backup into a copy and take the records from there.

**The project is lost or damaged.**

1. Stop the engine and the background jobs in Render, so that nothing works on half a database.
2. Create a new Supabase project in the same region with the sign-in settings of the old one (see [deployment](deployment.md)).
3. Check out the version that made the backup and apply its migrations: `pnpm supabase db push`.
4. Put the backup in. The script stops if the project isn't empty or the versions differ:

   ```bash
   scripts/restore.sh /safe/place/imboni-….backup
   ```
5. Run `scripts/hosted-database-roles.sql` for new database passwords.
6. Enter the new addresses, passwords and key in Render, with the **old** `IMBONI_ENCRYPTION_KEY`. Enter the new project address and public key in Vercel and deploy both apps again.
7. Start everything, check the Health page, sign in, open a document, and check the audit log's seal in one company.
8. Tell customers what was lost: everything after the backup. Payments made since then are at Flutterwave and the bank; record them again.

Everyone signs in again. Passwords and authenticator apps stay as they were.

**Another part fails.** AI service: runs repeat by themselves, then move to another model if the company allows it. Render or Vercel: deploy the same image and apps at another host, since nothing is stored there.

## When something goes wrong

1. **Write down the time and what you see.** One person leads, even if it is the only one.
2. **Stop the harm first.** What can be stopped without a new version:

   | Danger | Switch |
   |---|---|
   | AI employees do something wrong | Platform app, Settings: pause AI for every company. Or suspend one company |
   | Someone's sign-in is misused | Platform app, Accounts: suspend. It works at once |
   | An administrator's sign-in is misused | Another administrator switches them off under Administrators |
   | Wave of new sign-ups | Settings: close registration |
   | A key leaked | Replace it, see below |
3. **Find out.** Health page, logs by reference, both audit logs. Don't delete anything.
4. **Put it right,** and check that it worked as a customer would.
5. **Tell people.** Customers who are affected get a plain message. If personal data may have reached the wrong person, authorities may have to be told quickly, often within 72 hours. Call a lawyer the same day.
6. **Within a week,** write down what happened, why, and what changes so that it doesn't happen again. No blame.

One company seeing another's data is always the most serious kind: close the company API in Render first and ask questions after.

## Replacing secrets

| Secret | How | Effect |
|---|---|---|
| Database passwords | Run `scripts/hosted-database-roles.sql` again, enter the new addresses | The old ones stop at once, so expect a minute of errors |
| `SUPABASE_SECRET_KEY` | Create a second key in Supabase, enter it, then delete the old one | None |
| AI, OAuth and Flutterwave keys | New one at the service, enter it, delete the old one | None |
| `IMBONI_ENCRYPTION_KEY` | **Can't be exchanged yet.** With a new one, companies have to enter their AI keys and connect their services again | Only if it leaked |
| Someone's lost phone | **First make sure it is really them**, for example by calling a number you already know. Then Platform app, Accounts: *Lost phone…*. For an administrator, another administrator does it. If there is no other, the database owner deletes the authenticator in Supabase, under Authentication > Users | They are signed out everywhere, and the password alone opens the account. An administrator, or someone in a company that asks for two steps, sets up a new app the same day |

Replace them once a year, and the same day when someone who knew them leaves.

## Routine

| When | What |
|---|---|
| Daily | Health page: anything red, late jobs, new kinds of errors |
| Weekly | Dependabot's updates, if CI is green. Payments that fit no invoice |
| Monthly | `check-backup.sh` on a real backup. Who is still an administrator |
| Quarterly | A full restore into a new project. The load test before a larger launch |
| Yearly | Replace secrets. Have someone outside try to break in |
