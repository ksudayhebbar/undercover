"""UnderCover's context files, read once when the process starts."""

import re
from pathlib import Path
from typing import Any

import yaml

FOLDER = Path(__file__).parent
DOCUMENTS = {"policy_wording": "Policy wording", "claims_manual": "Claims manual"}
MOST_FOUND = 5

Source = dict[str, str]


def source_of(file: str, front: dict[str, Any]) -> Source:
    """Return where a file came from: its system, owner and review date."""
    return {"file": file, **front["source"]}


def read_yaml(name: str) -> tuple[dict[str, Any], Source]:
    """Read a YAML file and its source."""
    found = yaml.safe_load((FOLDER / f"{name}.yaml").read_text(encoding="utf-8"))
    return found, source_of(f"{name}.yaml", found)


def read_document(name: str) -> tuple[dict[int, dict[str, Any]], Source]:
    """Split a document into its numbered sections, and return them with its source."""
    text = (FOLDER / f"{name}.md").read_text(encoding="utf-8")
    _, front, body = text.split("---\n", 2)
    _, *parts = re.split(r"^## (\d+)\. (.+)$", body, flags=re.MULTILINE)
    sections = {
        int(number): {
            "document": name,
            "number": int(number),
            "title": title,
            "text": section.strip(),
        }
        for number, title, section in zip(*[iter(parts)] * 3, strict=True)
    }
    return sections, source_of(f"{name}.md", yaml.safe_load(front))


DICTIONARY, DICTIONARY_SOURCE = read_yaml("data_dictionary")
GLOSSARY, GLOSSARY_SOURCE = read_yaml("glossary")
PLANS, PLANS_SOURCE = read_yaml("plans")
RULES, RULES_SOURCE = read_yaml("claim_rules")
REFERENCE, REFERENCE_SOURCE = read_yaml("reference_data")
SECTIONS = {name: read_document(name) for name in DOCUMENTS}


def words_of(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def search_sections(query: str) -> list[dict[str, Any]]:
    """Return the sections with the most of the query's words, best first, each with
    the paragraph that has the most of them."""
    words = words_of(query)

    def score(text: str) -> int:
        return len(words & words_of(text))

    found = [
        (score(f"{section['title']} {section['text']}"), section)
        for sections, _ in SECTIONS.values()
        for section in sections.values()
    ]
    best = sorted(found, key=lambda pair: pair[0], reverse=True)[:MOST_FOUND]
    return [
        {
            "document": section["document"],
            "number": section["number"],
            "title": section["title"],
            "passage": max(section["text"].split("\n\n"), key=score),
            "file": f"{section['document']}.md",
        }
        for points, section in best
        if points
    ]
