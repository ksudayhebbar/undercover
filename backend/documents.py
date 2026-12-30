"""The policy wording and the claims manual, as seeding loaded them from context/. The
claim agent reads their sections in the context layer."""

import re

from sqlalchemy import Connection, select

from backend import db

TITLES = {"policy_wording": "Policy wording", "claims_manual": "Claims manual"}


def contents(conn: Connection) -> str:
    """List both documents' sections, for the end of the claim agent's instructions."""
    texts = {row.name: row.text for row in conn.execute(select(db.documents))}
    lists = []
    for name, title in TITLES.items():
        headings = re.findall(r"^## (\d+\. .+)$", texts[name], flags=re.MULTILINE)
        lists.append(f"## {title}, `{name}`\n\n" + "\n".join(headings))
    return "\n\n".join(lists)
