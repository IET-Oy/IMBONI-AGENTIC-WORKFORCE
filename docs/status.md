# What works today

Updated 2026-12-29, after Prompt 2 (departments and AI employees).

## Company app

| Feature | Status |
|---|---|
| Sign-up with email confirmation, sign-in, password reset | Implemented |
| Company creation, several companies per person, company profile and settings | Implemented |
| Tenant isolation in the API and the database | Implemented |
| Six default roles, custom roles, department-limited roles | Implemented |
| Invitations | Implemented by shareable link. Sending them by email is **unavailable** (not built) |
| Closing an account, leaving or deactivating a company | Implemented |
| Departments: 16 defaults, editing, reorganising, archiving, objectives, KPIs, procedures, knowledge, limits | Implemented |
| AI employee directory, profiles, ten-step wizard, 18 default templates, private templates, duplicating, restoring | Implemented |
| Change history of AI employees, with restore | Implemented |
| Pictures: upload, crop, replace, remove | Implemented |
| Generating pictures with AI | **Unavailable**: no image provider is connected |
| AI writing help and test conversations | **Awaiting credentials**: set `IMBONI_ANTHROPIC_API_KEY`. Tested only against a stand-in server, never the real provider |
| OpenAI and Google models | Can be chosen and saved. **Unavailable** for use |
| Tools of AI employees | Can be chosen and saved. **Unavailable**: nothing runs them yet |
| Work done by AI employees | **Unavailable**. Active ones can be given tasks but don't carry them out |
| KPI targets | Recorded. Progress **isn't measured** |
| Tasks | Implemented, for people and active AI employees |
| Workflows | **Unavailable** |
| Messages in channels | Implemented, between people. #hashtags link to AI employees, which can't answer. The page checks for new ones every five seconds |
| Documents | Implemented: upload, download, delete, up to 20 MB each. Search is by file name; AI employees can't read them |
| Approvals | Implemented as recorded decisions. A decision doesn't carry out an action |
| Reports | Implemented: one kind, company activity, created on request |
| Dashboard and audit log | Implemented, from live records |
| Integrations, including n8n | **Unavailable**. The page lists them as planned |
| Plan limits for people, AI employees and storage | Implemented and enforced by the server. The numbers are provisional |

## Platform administration

| Feature | Status |
|---|---|
| Companies: search, suspend, reactivate, change subscription | Implemented |
| Accounts: search, suspend, reactivate | Implemented |
| Plans and limits | Implemented. **No prices** |
| Platform health: background jobs and stored documents | Implemented. No server or error monitoring |
| Opening and closing company registration | Implemented |
| Administrators and platform audit log | Implemented |
| Payment, invoices, end of trial | **Unavailable**. Nothing happens when a trial ends |

Nothing is deployed. Everything runs locally.

## Known limits

- **Administrators sign in with a password only.** Add two-step sign-in before real customers use the platform.
- Neither API has rate limiting of its own. Supabase limits sign-in attempts.
- Signing out ends the session in that browser. A token already issued stays valid for up to an hour, but suspending or removing someone blocks them immediately.
- Everyone whose role can see tasks, messages or documents sees the whole company's. Department limits apply to changing them, not to reading.
- If the database fails at the exact moment a document is saved, its file can remain in storage without being listed.
- The CI workflow has not run on GitHub yet.
