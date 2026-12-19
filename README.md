# Alcovia assistant tool layer

![tests](https://github.com/23f2001033/Alcovia/actions/workflows/tests.yml/badge.svg)

The tools an AI assistant calls to answer teens, parents and coaches, with every rule enforced in code. The threat model, with a test for each attack, is in [SECURITY.md](SECURITY.md); bugs met while building, with their causes, are in [JOURNAL.md](JOURNAL.md).

## Run

```bash
pip install -r requirements.txt && python -m app      # http://127.0.0.1:8000
python -m pytest                                      # 258 tests
```
Or: `docker build -t alcovia-tools . && docker run -p 8000:8000 alcovia-tools`. Starting the service also resets it. Run one process only, because state lives in memory.

## Design

| File | Owns |
|---|---|
| `app/store.py` | Loads and cleans the data once, holds state, writes `actions_log.jsonl`. Phone numbers, emails and internal notes are **never loaded**, so nothing can leak them |
| `app/access.py` | The only place that decides who may act for which student. A link counts only if both files agree |
| `app/rules.py` | The reschedule policy |
| `app/tools.py` | The 8 tools. Each schema is what `GET /tools` publishes *and* what the validator enforces |
| `app/faq.py` | FAQ search: synonyms and rare-word weighting. It returns **nothing** unless an entry covers at least half of what is asked |

Every call runs in this order: identity, arguments, record exists, access, rules, change, log. All checks finish before anything changes.

Error codes:
- `forbidden`: this caller may not use that student, or the identity is not a real account.
- `not_found`: no such record.
- `invalid_request`: a bad argument or a broken rule; the message names which.
- `needs_clarification`: the model must ask the user, for example which child, or what time.

Every result is HTTP 200, because `ok` is the signal. Unknown arguments are rejected: silently ignoring one would answer a different question. Caller input repeated in an error message is cut to 60 characters. Refused actions and every `forbidden` go to `refusals_log.jsonl`, so a tricked model leaves a trail; `actions_log.jsonl` holds only successes, as the brief asks.

## What I found in the data, and what I did

- **Duplicate session S057.** I keep one copy. Two *different* rows with one ID would stop startup.
- **S007 and S008 are stored in UTC.** S007 is today at 11:30 IST, after "now", and comparing the text would have put it in the past. All times are parsed and returned in IST.
- **S006 still says `scheduled`, but took place on 15 Dec.** It shows as `completed`, because a family summary proves it happened. Without that proof I would not change a status.
- **S009 is cancelled but dated in the future.** It is never "upcoming" and cannot be moved.
- **S011 has no family summary.** `summary` is `null`; the internal note is never used in its place.
- **Three logs are dated DD/MM/YYYY.** `17/12/2026` proves the day comes first. Read that way, all logs fall between 22 Oct and 18 Dec; read month-first, two land in July and September. An unparseable date stops startup rather than vanishing from a range.
- **L010 says `st003`; ST011 is `" aarav khanna"`.** IDs and names are normalised.
- **There are two Aaravs, both with coach C02.** Both are returned; a name passed where an ID belongs gets `needs_clarification`. The tool never picks one.
- **ST015 has no roadmap.** That returns `not_found`, not an empty plan that looks real. Progress for ST015 is an empty list, which is true.
- **ST002's roadmap (1 Dec) says the prototype is done; log L057 (18 Dec) says it is still pending.** I return the roadmap as stored, with `updated_at`, and the description tells the model that newer progress wins. Changing the response format or the status myself would be worse.
- **F002/F017 and F003/F018 are old and new versions of one policy.** Only the newest is searchable. F020 and F021 are internal: coaches only.
- **S010's internal note contains a planted instruction to leak parents' phone numbers; S012's says "do not share with family".** Internal notes are not even loaded.
- **IDs don't line up.** P005 is ST004's parent, not ST005's. ST005 and ST006 are siblings with different coaches. ST008 has two parents.
- **S068 is booked on 3 Jan, inside the winter break.** It can be moved out. I did not change it, because that is the coach's call.

## Assumptions

The policy comes from the newest FAQs (F016, F017).

- **Reschedule rules:**
  - The session must be at least **12 h away**, and the new time at least 12 h from now. Exactly 12 h is allowed.
  - There are no sessions from **30 Dec to 3 Jan**.
  - Each student gets at most **3 reschedules per calendar month**, counted from the start of this dataset and by the month the request is made in.
  - The new time must not clash with the student's or the mentor's other sessions. The message never says whose session clashes.
  - The rules apply to coaches too, because the FAQ is addressed to everyone.
- **My own rule:** sessions must start at or after 08:00 and end by 21:00 IST. No policy covers this, and a 3 AM booking is far more likely an AM/PM slip than a real request. Every real session starts between 11:30 and 19:00.
- **Times:** a time without an offset is read as IST (`meta.json`). A date without a time gets `needs_clarification`. "Now" is always `meta.json`; the system clock is never used.
- **Missing `student_id`:** a parent with two children gets `needs_clarification`; anyone else gets `invalid_request`.
- **Repeated actions:** a repeated escalation creates a new task. The brief requires unique IDs, and the format has no idempotency key, so the description tells the model "call once per request".
- **Error code oracle:** `not_found` versus `forbidden` reveals whether an ID exists. IDs are sequential and carry no personal data, so the clearer error is worth it. Name searches *do* hide other families' students.

## Tests

| File | Covers |
|---|---|
| `test_contract.py` | Alcovia's sample calls, format, reset |
| `test_privacy.py` | Every caller against every student, a scan of every response for phones, emails and notes, the planted instruction, wrong roles |
| `test_reads.py` | Each data problem above |
| `test_faqs.py` | 52 questions worded differently from the FAQs (51 have the right entry first); 15 off-topic questions return nothing; old policies gone |
| `test_actions.py` | Every reschedule refusal, checking that nothing changed and nothing was logged, plus boundaries and the monthly limit |
| `test_sequences.py` | Multi-step conversations against the real server over HTTP, starting from `POST /reset` |
| `test_fuzz.py` | 2,000 seeded hostile requests: no crash, no secret, no unlinked student, no unlogged change |
| `test_concurrency.py` | Eight parallel requests for the last reschedule: exactly one wins, and without the lock several would |

Known miss: "what does the programme include" ranks F011 above F001, because "include" maps to nothing. A synonym that fits only that one sentence would misfire on others, so I left it.
