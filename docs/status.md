# What works today

Updated 2026-12-29, after stage 1.

| Feature | Status |
|---|---|
| Sign-up with email confirmation, sign-in, password reset | Implemented |
| Company creation, several companies per person, company settings | Implemented |
| Tenant isolation in the API and the database | Implemented |
| Roles: owner, admin, manager, member, viewer | Implemented |
| Invitations | Implemented by shareable link. Sending by email is **awaiting credentials** |
| User limit per plan | Implemented. The limit of 10 is provisional |
| Audit log with search, action and date filters | Implemented |
| Desktop, tablet and phone layouts, light and dark | Implemented. CI checks the light theme at all three sizes; dark was checked once by hand-run tests on desktop |
| Trial | End date is shown. Nothing happens when it passes until billing is built |
| Suspended workspaces are read-only | Enforced. There is no screen for suspending one yet |
| Payment, paid plans, platform administration | Unavailable (stage 8) |
| Departments, AI employees, AI execution, workflows, n8n | Unavailable (stages 2 to 6) |
| Deployment | Not deployed. Runs locally |

## Known limits

- Manager, member and viewer currently have the same access, because there is nothing yet for them to work on. They diverge from stage 2.
- Signing out ends the session in that browser. An access token already issued stays valid for up to an hour, but removing someone from a company blocks them immediately.
- The API has no rate limiting of its own. Supabase limits sign-in attempts.
