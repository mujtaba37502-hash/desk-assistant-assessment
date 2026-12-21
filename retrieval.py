"""Owner-scoped retrieval for the small, versioned document fixture."""

import re

STOP = set("a an and are at can do for how i is me of on our the to we what when with".split())
RELATED = {
    "client": {"customer", "external", "vendor"},
    "external": {"client", "vendor", "customer"},
    "meeting": {"meetings", "appointments", "booking", "meet"},
    "meetings": {"meeting", "appointments", "booking", "meet"},
    "reception": {"desk", "lobby"},
    "office": {"front", "reception"},
    "open": {"hours", "opening"},
    "duration": {"minutes", "long"},
}


def words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower())) - STOP


def rank(query, documents, weighted=True):
    terms = words(query)
    expanded = {word for term in terms for word in RELATED.get(term, ())} - terms
    scores = []
    for doc in documents:
        title = words(doc["title"])
        body = words(doc["excerpt"])
        if weighted:
            score = 3 * len(terms & title) + len(terms & body) + 0.75 * len(expanded & (title | body))
            if score < 3 or not ((terms - {"policy", "policies", "guidelines", "meeting", "meetings"})
                                 & (title | body) or expanded & title):
                continue
        else:
            score = len(terms & (title | body))
            if not score:
                continue
        scores.append((score, doc["filename"], doc))
    return max(scores, default=(0, "", None), key=lambda row: row[:2])[2]
