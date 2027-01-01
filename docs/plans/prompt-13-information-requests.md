# Plan: Prompt 13, asking for missing information

Source: `docs/prompts/17-information-requests.md`.

## Reused
The departments' lists of records, the library with its reading and virus check, notifications, the engine, the cost limits for AI, autonomy rules, and the document requests of Prompt 11, which became part of this module.

## Built
| Part | Where |
|---|---|
| What each department needs, and the defaults | `modules/requirements` |
| Requests: asking, answering, checking by people, changing the entry | `modules/information/requests.py` |
| Looking for gaps, reminders, passing on | `modules/information/looking.py` |
| Checking a file: fixed rules, then the AI employee | `modules/information/checking.py` |
| Tables, and which company is due | `supabase/migrations/20270101090000_information_requests.sql` |
| Pages | `apps/web/src/components/information-requests.tsx`, `request-page.tsx`, `requirement-dialog.tsx` |

## Decisions
1. **Plain code finds the gaps, not a model.** It costs nothing, finds the same each time and can't make up a need.
2. **Three kinds of need:** a file for each entry of a list, a document that always has to be there, and something for each period. A period can depend on the list having new entries, so FINN asks for no receipts when nothing was sold.
3. **Nothing from before the start.** Only entries added or changed after a requirement began count, so a company isn't asked about years of old entries.
4. **The same thing is asked once.** The database refuses a second request for the same entry or period, and a second open one of the same AI employee.
5. **Uploaded isn't verified.** Fixed rules come first. If one fails, no model is asked. An AI employee's "good" counts only with a passage that is really in the file, and never where a person has to confirm.
6. **One receipt proves one entry**, also under another name.
7. **Nobody confirms their own file**, except an owner, who may be alone.
8. **The entry changes by itself only if the AI employee may do that on its own** under the company's autonomy rules. Otherwise a person confirms the exact change.
9. **No flood.** At most five new requests a day for one person. The company can change that.

## Not in this module
Searching connected outside services for missing files, requests by email, public holidays, and answering with typed information in place of a file or an entry.
