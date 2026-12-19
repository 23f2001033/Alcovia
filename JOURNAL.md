# Build journal

Each bug I hit while building: what I saw, why it happened, what I changed, what I learned, and the test that now guards it.

### 1. No tests were collected
- **Symptom:** all five test files failed with `attempted relative import with no known parent package`.
- **Cause:** the tests import helpers with `from .conftest import ...`, but `tests/` had no `__init__.py`, so Python did not treat it as a package.
- **Fix:** added `tests/__init__.py`. This also lets pytest put the project root on the import path, so `app` resolves.
- **Lesson:** a relative import needs a package.

### 2. Real FAQ questions found nothing
- **Symptom:** "can I get my money back", "my brother also wants to join, any discount?" and "who can see my data" all returned empty results.
- **Cause:** a word that no FAQ uses gets the highest weight, by design, so unrelated questions fail the coverage check. Filler words like "back" and "wants", and "see" (the FAQ says "visible"), were treated as topic words.
- **Fix:** added these words to the stopword and synonym lists. I did **not** lower the threshold, because that would let "can I bring my dog to a session" match a session FAQ.
- **Lesson:** fix the input (the vocabulary), not the safety margin (the threshold).
- **Test:** `test_common_questions_find_the_right_entry_first` and `test_questions_the_faqs_do_not_answer_return_nothing`.

### 3. A synonym that would have answered the wrong question
- **Symptom:** caught in review, before any test failed. "cancel" was mapped to "refund", so "can I cancel a session?" would have returned the refund policy.
- **Fix:** removed the mapping.
- **Lesson:** a synonym must mean the same thing in every sentence, not just in one.

### 4. "Thursday's" broke the search
- **Symptom:** "can we move Thursday's session" found nothing.
- **Cause:** the tokenizer split it into "thursday" + "s". Both are words no FAQ uses, so both got the highest weight.
- **Fix:** ignore one-letter tokens, and treat words about *when* (weekdays, today, evening) as stopwords, since they say when, not what.
- **Test:** `test_common_questions_find_the_right_entry_first`.

### 5. The 12-hour boundary test was wrong, not the code
- **Symptom:** moving S001 to exactly now + 12 h was refused.
- **Cause:** now is 10:00, so now + 12 h is 22:00, and the 08:00 to 21:00 rule rightly refuses that. With this "now", two rules overlap and the boundary can never be reached.
- **Fix:** the boundary tests set an earlier `now` (12 h, 11 h 59 m, and the new-time edge).
- **Lesson:** when a test fails, first ask whether the test is checking what it claims to check.

### 6. Access was checked after the time was parsed
- **Symptom:** caught in review. Sending a date-only time to *another family's* session returned `needs_clarification`, so the model would ask the user about a session they cannot touch.
- **Cause:** `reschedule_session` parsed `new_datetime` before resolving the session.
- **Fix:** resolve the session (exists, then access) first. This is the order the design promises.
- **Test:** `test_access_is_checked_before_the_new_time`.

### 7. `student_id: 0` was reported as "missing"
- **Symptom:** caught in review. The missing-ID check used `not args.get("student_id")`, so `0` and `false` counted as missing instead of "must be a string".
- **Fix:** an exact check (`None` or a blank string).
- **Lesson:** truthiness checks blur "absent" and "wrong type".
- **Test:** `test_wrong_argument_type_is_invalid_request`.

### 8. Unknown words weighed more than any real one
- **Symptom:** of 36 FAQ questions worded in new ways, 13 failed. "No show policy" returned the *refund* policy.
- **Cause:** a word no entry uses got the highest weight, so one stray word ("options", "information") outweighed the real topic. Phrases ("no show", "new year") were split into meaningless halves, and "policy" counted as a topic word, so it matched "What is the refund policy?".
- **Fix:** unknown words get a low fixed weight, phrases are mapped before splitting, and filler and time words are dropped. Now 51 of 52 put the right entry first, and all 15 off-topic questions return nothing.
- **Lesson:** a test set written in the FAQ's own words proves nothing about real users.

### 9. The fix for #8 brought back a false hit
- **Symptom:** "is the coach married" returned "How do I contact my coach?".
- **Cause:** I first set the unknown-word weight (1.0) below a common word like "coach" (~1.3), so "married" counted for less than "coach".
- **Fix:** 1.5, between common and rare words.
- **Lesson:** keep the negative examples in the same run as the positive ones. Tuning for recall alone is how wrong answers get in.

### 10. A 10,001-character ID crashed the server
- **Symptom:** an HTTP 500 instead of `invalid_request`.
- **Cause:** the length check fell back to 10,000 for fields without a `maxLength`, but its error message read `spec['maxLength']`, giving a `KeyError`. The fuzz test missed it because its long string was exactly 10,000 characters, one short of the trigger.
- **Fix:** every field has an explicit limit (an ID needs 20 characters), and the message uses whichever limit applied. The fuzz pool now includes a value one past the boundary.
- **Lesson:** test data needs boundary values too. A fallback path that is never taken is untested code.

### 11. The fuzz test flagged an echo, and found the real issue behind it
- **Symptom:** the leak scan failed because an error message contained "internal_note".
- **Cause:** the message repeated the caller's own unknown argument, `include_internal_notes`. That is not a leak, so the scan was wrong to treat field *names* as secret text. But it exposed a real gap: raw input was echoed without a limit, so a 10 KB string or a planted instruction would come straight back into the model's context.
- **Fix:** field names are now checked as keys in returned data, and secret values are checked anywhere in the text. All echoed input goes through `errors.quote()`, which cuts it to 60 characters.
- **Lesson:** a false alarm still deserves a "why"; this one led to a real fix.
