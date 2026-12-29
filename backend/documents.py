"""The policy wording and the claims manual, in their numbered sections."""

import re
from typing import Literal

from backend import db

FILES = {"wording": "policy_wording.md", "manual": "claims_manual.md"}
TITLES = {"wording": "Policy wording", "manual": "Claims manual"}
Name = Literal["wording", "manual"]
MOST_FOUND = 5


def sections(document: str) -> dict[str, dict[str, str]]:
    """Split a document into its numbered sections, keyed by number."""
    text = (db.DATA / FILES[document]).read_text(encoding="utf-8")
    found = {}
    for part in text.split("\n## ")[1:]:
        heading, _, body = part.partition("\n")
        number, _, title = heading.partition(". ")
        found[number] = {"section": number, "title": title, "text": body.strip()}
    return found


def search(query: str) -> list[dict[str, str]]:
    """Return the sections with the most of the query's words, best first, each with
    the paragraph that has the most of them."""
    words = set(re.findall(r"\w+", query.lower()))

    def score(text: str) -> int:
        return len(words & set(re.findall(r"\w+", text.lower())))

    found = [
        {"document": document, **section}
        for document in FILES
        for section in sections(document).values()
    ]
    scored = [(score(f"{s['title']} {s['text']}"), s) for s in found]
    best = sorted(scored, key=lambda pair: pair[0], reverse=True)[:MOST_FOUND]
    return [
        {
            "document": s["document"],
            "section": s["section"],
            "title": s["title"],
            "passage": max(s["text"].split("\n\n"), key=score),
        }
        for points, s in best
        if points
    ]
