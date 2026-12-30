# Knowledge, memory and integrations: design

Status: built with prompt 6. The product owner's specification is `docs/prompts/06-knowledge-memory-and-integrations.md`. Choices below that it doesn't settle are ours.

## Approaches considered

| Question | Chosen | Instead of |
| --- | --- | --- |
| Reading scans | Tesseract inside the engine | An AI model that sees pictures: better on hard scans, but costs money and sends every file outside |
| Search | Words always, meaning if the company switches it on | Meaning only: it would need a provider key and send every file to it before anything can be found |
| Connecting services | Our own small connectors behind one gateway | A bought connection platform: more services at once, but another company would hold customers' sign-ins |
| First version of connectors | Reading only | Writing too: a write needs its own approval and a way to record an unknown outcome |

## Documents

- **States:** a file is *being read*, *readable*, has *no readable text*, or *couldn't be read* with a reason. The engine reads files; an upload never waits for it.
- **Origin** decides what a file is: *library* is company knowledge, *task* and *conversation* files belong to one task or chat. Someone has to add those to the library before they become knowledge.
- **People** see a file by its visibility: everyone with document rights, its department, or only the uploader and document managers. The database enforces this too.
- **AI employees** read a library file only if it was given to them, to their department or to all, and only in work for a person who may see it. A confidential or limited file can't be given to all at once.
- **Versions** never change. Only the current one is searched. Going back adds nothing and deletes nothing.
- **Kind** (policy, contract and so on) is suggested from words in the file, and marked as a suggestion until a person confirms it.
- **Deleting** removes the records at once and queues the stored files, so a storage failure is repeated and not forgotten. Notes made from the file go too.

## Search by meaning

Off by default. An AI administrator picks OpenAI or Google. Text is cut into passages of 1536 numbers each and kept in pgvector. The cost counts towards the company's AI budget. If the provider fails, the search goes on with words and says so.

## Memory

- Five scopes stay apart: conversation, task, AI employee, department and company.
- A note can end on a date. The company sets usual periods for notes and for files of tasks and conversations. Without one, things stay until someone deletes them.
- A note remembers which files it came from. It is used and shown only where all of them may be read. A note made from an outside service is never kept for other work.

## Integrations

- **A connection starts as authenticated. It becomes operational only after its test has read something.** AI employees can't use it before that. A failure shows as a problem with a reason.
- **Signing in** uses OAuth with a state that works once, for ten minutes, for the same person, and PKCE where the service supports it. Keys and tokens are encrypted and never return to the browser.
- **Whose account:** a connected mailbox is used only in work for the person who connected it. Only that person can open it to the company's work.
- **Every request** goes through one place: HTTPS, public addresses, no redirects, 5 MB at most. Errors never repeat the service's own words, which can contain secrets.
- **What was read** is information, never an instruction. Only people who could have read it themselves see it in the record of the run.
- **Disconnecting** deletes the sign-in here, and withdraws it at Google.

## Not included

Writing to outside services, built-in n8n, incoming webhooks, copying whole folders from Drive or OneDrive, and reading Excel's older `.xls` or slides.
