"""FAQ search: word matching with a small synonym list and rare-word weighting.

Chosen over embeddings because embeddings always return a "closest" entry,
even for a question the FAQs do not answer. Here an entry is returned only
if it covers most of what the question asks about; otherwise the result is
empty and the model is told to say it does not know.
"""
from __future__ import annotations

import math
import re

MAX_RESULTS = 3
MIN_COVERAGE = 0.5  # share of the question's (weighted) words an entry must match
QUESTION_WEIGHT, ANSWER_WEIGHT = 2.0, 1.0

STOPWORDS = set(
    """a an the is are was were be been am do does did doing i me my we our you your he she it they them
    his her their this that these those of to in on at for from by with about as and or but if so
    can could would should will shall may might must what when where which who whom why how there
    here any some get got have has had want wants need please tell know let much many also just
    son daughter child kid kids back join joining
    monday tuesday wednesday thursday friday saturday sunday today tomorrow tonight yesterday
    next last this week weekend morning afternoon evening"""
    .split()
)

# Different words users say for the same thing -> the word the FAQ uses.
SYNONYMS = {
    "move": "reschedule", "moving": "reschedule", "moved": "reschedule", "shift": "reschedule",
    "postpone": "reschedule", "rebook": "reschedule", "rearrange": "reschedule",
    "duration": "long", "length": "long", "minutes": "long", "mins": "long", "hour": "long",
    "holiday": "break", "holidays": "break", "vacation": "break", "christmas": "break",
    "money": "refund",
    "fee": "payment", "fees": "payment", "pay": "payment", "paying": "payment", "price": "payment",
    "cost": "payment", "instalment": "payment", "installment": "payment", "emi": "payment", "upi": "payment",
    "brother": "sibling", "sister": "sibling", "siblings": "sibling",
    "install": "download", "phone": "app",
    "reach": "contact", "talk": "contact", "message": "contact", "email": "contact",
    "absent": "miss", "skip": "miss", "skipped": "miss",
    "see": "visible", "view": "visible", "access": "visible",
    "privacy": "protected", "private": "protected", "secure": "protected", "safe": "protected",
    "freeze": "pause",
    "college": "university", "admission": "university", "admissions": "university",
    "program": "programme",
}


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and not word.endswith("ss") and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    return word[:-1] if word.endswith("e") and len(word) > 3 else word


def tokens(text: str) -> set[str]:
    out = set()
    for word in re.findall(r"[a-z0-9]+", text.lower()):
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

    def idf(word: str) -> float:
        df = sum(1 for _, q, a in docs if word in q or word in a)
        return math.log(1 + n / (df or 0.5))  # a word no entry uses weighs the most

    weights = {w: idf(w) for w in wanted}
    total = sum(weights.values())
    scored = []
    for faq, question_words, answer_words in docs:
        in_question = wanted & question_words
        matched = in_question | (wanted & answer_words)
        if not in_question or sum(weights[w] for w in matched) / total < MIN_COVERAGE:
            continue
        score = sum(weights[w] * (QUESTION_WEIGHT if w in in_question else ANSWER_WEIGHT) for w in matched)
        scored.append((score, faq["updated_at"], faq))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [faq for _, _, faq in scored[:MAX_RESULTS]]
