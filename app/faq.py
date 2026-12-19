"""FAQ search: word matching with synonyms and rare-word weighting.

Chosen over embeddings because embeddings always return a "closest" entry,
even for a question the FAQs do not answer. Here an entry is returned only
if it matches most of what the question is about; otherwise the result is
empty and the model is told to say it does not know.

How a query is scored against one entry:
1. Both are cut into words: phrases and synonyms mapped, filler dropped, endings stripped.
2. Each query word is weighted by how rare it is among the entries (rare = telling).
   A word no entry uses gets a low fixed weight: it may be off-topic chatter
   ("options", "information"), and on its own it must not sink a good match.
3. Coverage = weight of matched query words / weight of all query words.
   Below MIN_COVERAGE the entry is dropped. Matches in the question count double.
"""
from __future__ import annotations

import math
import re

MAX_RESULTS = 3
MIN_COVERAGE = 0.5
QUESTION_WEIGHT, ANSWER_WEIGHT = 2.0, 1.0
UNKNOWN_WORD_WEIGHT = 1.5  # between a common word ("coach", ~1.3) and a rare one (~3)

STOPWORDS = set(
    """a an the is are was were be been am do does did doing i me my we our you your he she it they them
    his her their this that these those of to in on at for from by with about as and or but if so
    can could would should will shall may might must what when where which who whom why how there
    here any some get got have has had want wants need needs please tell know let much many also just
    son daughter child childs children kid kids back join joining take
    monday tuesday wednesday thursday friday saturday sunday today tomorrow tonight yesterday
    next last this week weekend morning afternoon evening time times timing timings schedule held
    policy policies rule rules happen happens"""
    .split()
)

# Multi-word phrases, replaced before the text is cut into words.
PHRASES = {
    "no show": "miss", "no-show": "miss", "money back": "refund", "new year": "break",
    "change the time": "reschedule", "change a session": "reschedule", "change my session": "reschedule",
    "change the session": "reschedule", "change the date": "reschedule", "take a break": "pause", "time off": "pause", "check in": "checkin", "check-in": "checkin",
}

# Different words users say for the same thing -> the word the FAQ uses.
SYNONYMS = {
    "move": "reschedule", "moving": "reschedule", "moved": "reschedule", "shift": "reschedule",
    "postpone": "reschedule", "rebook": "reschedule", "rearrange": "reschedule",
    "duration": "long", "length": "long", "minutes": "long", "mins": "long", "hour": "long",
    "holiday": "break", "holidays": "break", "vacation": "break", "christmas": "break",
    "money": "refund", "reimburse": "refund",
    "fee": "payment", "fees": "payment", "pay": "payment", "paying": "payment", "price": "payment",
    "cost": "payment", "instalment": "payment", "installment": "payment", "emi": "payment", "upi": "payment",
    "options": "method", "option": "method", "ways": "method",
    "brother": "sibling", "sister": "sibling", "siblings": "sibling",
    "install": "download", "phone": "app", "link": "download",
    "reach": "contact", "talk": "contact", "message": "contact", "email": "contact",
    "absent": "miss", "skip": "miss", "skipped": "miss", "missing": "miss",
    "see": "visible", "view": "visible", "access": "visible",
    "information": "data", "info": "data", "details": "data", "record": "data", "records": "data",
    "privacy": "protected", "private": "protected", "secure": "protected", "safe": "protected",
    "freeze": "pause", "paused": "pause",
    "switch": "change", "swap": "change", "replace": "change", "different": "change",
    "class": "session", "classes": "session", "lesson": "session", "lessons": "session", "meeting": "session",
    "old": "age", "aged": "age", "ages": "age", "year-old": "age",
    "college": "university", "admission": "university", "admissions": "university",
    "program": "programme", "course": "programme",
    "certificates": "certificate", "certified": "certificate",
}


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and not word.endswith("ss") and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    return word[:-1] if word.endswith("e") and len(word) > 3 else word


def tokens(text: str) -> set[str]:
    text = text.lower()
    for phrase, replacement in PHRASES.items():
        text = text.replace(phrase, f" {replacement} ")
    out = set()
    for word in re.findall(r"[a-z0-9]+", text):
        if len(word) < 2 or word in STOPWORDS:  # "Thursday's" splits into "thursday" + "s"
            continue
        out.add(_stem(SYNONYMS.get(word, word)))
    return out


def search(faqs: list[dict], query: str) -> list[dict]:
    """Best entries first. `faqs` must already be limited to what this caller may see."""
    wanted = tokens(query)
    if not wanted or not faqs:
        return []
    docs = [(faq, tokens(faq["question"]), tokens(faq["answer"] + " " + faq["category"])) for faq in faqs]
    n = len(docs)

    def weight(word: str) -> float:
        df = sum(1 for _, q, a in docs if word in q or word in a)
        return math.log(1 + n / df) if df else UNKNOWN_WORD_WEIGHT

    weights = {w: weight(w) for w in wanted}
    total = sum(weights.values())
    scored = []
    for faq, question_words, answer_words in docs:
        in_question = wanted & question_words
        matched = in_question | (wanted & answer_words)
        if sum(weights[w] for w in matched) / total < MIN_COVERAGE:
            continue
        score = sum(weights[w] * (QUESTION_WEIGHT if w in in_question else ANSWER_WEIGHT) for w in matched)
        # Tie-break: the entry whose own question is most covered by the query is the more specific answer.
        specificity = len(in_question) / len(question_words) if question_words else 0
        scored.append((score, specificity, faq["updated_at"], faq))
    scored.sort(key=lambda item: item[:3], reverse=True)
    return [item[3] for item in scored[:MAX_RESULTS]]
