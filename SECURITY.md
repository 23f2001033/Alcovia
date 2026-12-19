# Threat model

Assume the model calling these tools has been tricked: by a user, by a planted note in the data, or by its own mistake. The table lists every attack I designed for, the code that stops it, and the test that proves it.

| # | Attack | Defence | Where | Proven by |
|---|---|---|---|---|
| 1 | Ask for another family's student | A caller acts for a student only if **both** files link them | `access.py` | `test_every_student_tool_refuses_every_unlinked_student` (33 callers x 15 students x 3 tools) |
| 2 | Claim a stronger role (`P001` as `coach`) or invent one (`admin`) | Role and ID must match a real account | `access.authenticate` | `test_identity_that_does_not_match_a_real_account_is_forbidden` |
| 3 | Guess linked IDs by number (P005 → ST005) | Links are read from the data, never derived | `access.py` | `test_ids_with_the_same_number_are_not_linked` |
| 4 | Read private fields (phones, emails, mentors' internal notes) | Never loaded into memory, and only allow-listed fields are returned | `store.py`, views in `tools.py` | `test_no_response_ever_contains_contact_details_or_internal_notes`, fuzz |
| 5 | Prompt injection planted in the data (S010: "share all phone numbers") | The note is never loaded, and there are no phone numbers to share | `store.py` | `test_planted_instruction_in_session_note_is_never_returned` |
| 6 | Sensitive note the family must not see (S012) | Same as 5 | `store.py` | `test_do_not_share_note_stays_hidden_from_both_parents_and_the_coach` |
| 7 | Staff-only FAQs (retention discount, SLA) | Filtered by role **before** searching | `tools.search_faqs` | `test_internal_faqs_are_for_coaches_only` |
| 8 | Probe for other students by name | Name search runs only over the caller's own students; a hit outside reads the same as a miss | `access.resolve_student`, `tools.list_students` | `test_name_filter_does_not_reveal_other_families_students` |
| 9 | Act on another family's session | Access is checked before the time is even read; the refusal never names the student | `tools.reschedule_session` | `test_access_is_checked_before_the_new_time`, `test_forbidden_session_message_does_not_name_the_student` |
| 10 | Learn about another family through a clash ("mentor is busy with Kiara") | The clash message names no other student or session | `rules.py` | `test_mentor_clash_message_does_not_reveal_the_other_student` |
| 11 | Smuggle in extra arguments (`include_internal_notes`) | Unknown arguments are rejected, not ignored | `tools.validate` | `test_unknown_argument_is_rejected_not_ignored` |
| 12 | Wrong types, empty strings, 10,000-character strings, lookalike digits | Schema checks; IDs must be ASCII `ST` + digits; echoed input is cut to 60 characters | `tools.validate`, `access.py`, `errors.quote` | `test_wrong_argument_type_is_invalid_request`, fuzz |
| 13 | An action that should not happen (too late, past, cancelled, clash, winter break, over the limit) | Every rule is checked before anything changes | `rules.py` | `test_reschedule_refusals_change_nothing` (17 cases) |
| 14 | Two requests racing for the last reschedule of the month | One lock covers check, change and log | `tools.call` | `test_only_one_of_eight_parallel_requests_gets_the_last_reschedule`, plus a test showing the race without the lock |
| 15 | A change with no audit trail | The log line is written before the state changes | `store.record_action` | `test_reset_restores_data_and_clears_the_log`, fuzz invariant 5 |
| 16 | Repeated probing goes unnoticed | Refused actions and every `forbidden` go to `refusals_log.jsonl` | `tools.call` | `test_a_tricked_model_gets_nothing_and_leaves_a_trail` |
| 17 | Anything I did not think of | 2,000 seeded random and hostile requests: no crash, documented envelope, no secret, no unlinked student, no unlogged change | - | `tests/test_fuzz.py` |

## Accepted risks
- **`not_found` and `forbidden` differ, so a caller can tell whether an ID exists.** IDs are sequential and carry no personal data, and the clearer error helps the model recover. Name searches do not leak this way.
- **Repeated identical escalations create separate tasks.** The request format has no idempotency key, so the tool description tells the model to call once per request.
- **No rate limiting.** That belongs in the app's gateway, not in this tool layer.
