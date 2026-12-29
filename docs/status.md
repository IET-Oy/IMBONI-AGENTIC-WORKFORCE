# What works today

Updated 2026-12-29, after Prompt 1 (SaaS foundation).

## Company app

| Feature | Status |
|---|---|
| Sign-up with email confirmation, sign-in, password reset | Implemented |
| Company creation, several companies per person, company profile and settings | Implemented |
| Tenant isolation in the API and the database | Implemented |
| Six default roles, custom roles, department-limited roles | Implemented |
| Invitations | Implemented by shareable link. Sending them by email is **unavailable** (not built) |
| Closing an account, leaving or deactivating a company | Implemented |
| Departments | Implemented |
| AI employee directory | Implemented as profiles. AI employees **cannot do any work**: there is no AI engine yet |
| Tasks | Implemented, for people |
| Workflows | **Unavailable** |
| Messages in channels | Implemented, between people. The page checks for new ones every five seconds |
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
