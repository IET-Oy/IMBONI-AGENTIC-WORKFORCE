# Prompt 2 plan: departments and AI employees

Source: `docs/prompts/02-department-and-employee-management.md`. Extends the workforce module instead of replacing it.

| Section | Already there | Added now |
|---|---|---|
| 1. Departments | Name, description, lead, archive | 16 defaults, sub-departments, inactive state, objectives, KPIs, SOPs, knowledge, limits for AI employees |
| 2. Templates | None | 18 default templates, kept in code |
| 3. Profiles | Name, hashtag, title, department, biography | Full profile, reporting lines, portrait, history, task and message history |
| 4. Wizard | None | Ten steps; nothing is created until the last one |
| 5. Portraits | None | Upload, crop, replace, remove. Generation has no provider |
| 6. Templates | None | Private templates, duplicate, restore default |
| 7. Interface | Card list | Directory with filters and previews, department pages, profile pages |

## Decisions

- **An AI employee is its id.** Every hashtag it has used stays reserved for it, so an old mention still finds it and nobody else can take it over.
- **Default templates are copied, never linked.** Changing a template later cannot change a company's employees.
- **Every saved change writes a full version.** Any version can be restored, which itself becomes a new version.
- **"Active" means it can be given tasks.** It does not carry them out until the AI engine exists, and the screens say so.
- **A department sets the ceiling** for its AI employees: which tools they may use and how independently they may work. The effective limit is worked out when it is read, never copied.
- **Money, legal, personnel, security and production actions always need approval.** A profile can add to that list but not shorten it.
- **Tools are choices for later.** None can run until the tool gateway exists, so each is labelled unavailable.
- **AI writing help and test conversations** call Anthropic through the server. Without a key they report "awaiting credentials". OpenAI and Gemini can be chosen for a profile, but have no adapter until the AI engine is built.
- **No database connection is held while waiting for a model**, and each company has a daily limit that is reserved before the call.
- **Portraits are re-encoded on the server**, which removes location data and anything hidden in the file.
