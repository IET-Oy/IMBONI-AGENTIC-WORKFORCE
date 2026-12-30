# Imboni AI Workforce

Commercial multi-tenant AI workforce SaaS, owned by Imboni Emerging Technologies Oy (IET), Finland.

**Read `docs/prompts/00-master-instructions.md` before any module work.** It is the product owner's master prompt and applies to every task here.
Architecture and build order: `docs/superpowers/specs/2026-12-29-platform-foundation-design.md` (check its Status line before relying on it).

## Rules most easily broken

- Every tenant-owned table has `tenant_id`, RLS enabled and forced, and a cross-tenant isolation test.
- Permissions, approvals and quotas are enforced in backend code, never by a prompt. Recheck them at the moment of execution.
- Reference agents by immutable ID, never by name or hashtag.
- No fake integrations, AI output or success messages. Label every feature: implemented, simulated, awaiting credentials or unavailable.
- Never show demo values as live data.
- Secrets stay on the server and out of the repository.
- Colours: the dark blue of the logo, brass and graphite on ivory glass, from the tokens in `packages/ui`. No pink, violet or bright blue.
- Every page, new ones too, uses the photo background, floating glass cards and phone-style look from `packages/ui` (see "The glass interface" in `docs/architecture.md`). No page gets its own look. The only exception is the front page for visitors, which the product owner designed separately.
- For each module: inspect, reuse, plan, implement, migrate, test, verify end to end, document.
