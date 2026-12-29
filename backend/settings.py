"""The platform's settings, which a senior handler can change."""

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, insert, select, update

from backend import configuration, db
from backend.auth import HANDLER, SeniorHandler
from backend.db import Db

router = APIRouter()

HIGHEST = {"objective.accuracy": 1, "objective.grade": 3, "agents": db.MAX_AGENTS}


class NewValue(BaseModel):
    value: float = Field(ge=0, allow_inf_nan=False)


def read(conn: Connection) -> dict[str, float]:
    """Return every setting by name."""
    return {row.name: row.value for row in conn.execute(select(db.settings))}


def check(name: str, value: float) -> None:
    """Raise a 422 when a setting can't take a value."""
    highest = HIGHEST.get(name)
    if highest is not None and value > highest:
        raise HTTPException(422, f"The highest value is {highest}")
    if name == "agents" and (value < 1 or value != int(value)):
        raise HTTPException(422, "The agents at once must be a whole number from 1")


@router.get("/api/settings", operation_id="get_settings", dependencies=HANDLER)
def get_settings(conn: Db) -> dict[str, Any]:
    """Get the settings, their changes, newest first, and the models allowed."""
    newest = select(db.setting_changes).order_by(db.setting_changes.c.id.desc())
    return {
        "settings": read(conn),
        "changes": [dict(change) for change in conn.execute(newest).mappings()],
        "models": configuration.models_allowed(),
    }


@router.put("/api/settings/{name}", operation_id="change_setting")
def change_setting(
    name: str, new: NewValue, handler: SeniorHandler, conn: Db
) -> dict[str, float]:
    """Change a setting as the signed-in handler. It applies from now on."""
    old = read(conn).get(name)
    if old is None:
        raise HTTPException(404, f"No setting {name}")
    check(name, new.value)
    conn.execute(
        update(db.settings).where(db.settings.c.name == name).values(value=new.value)
    )
    conn.execute(
        insert(db.setting_changes).values(
            name=name,
            old_value=old,
            new_value=new.value,
            changed_by=handler["handler_id"],
        )
    )
    return {name: new.value}
