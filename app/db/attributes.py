"""Helpers for reading and writing attribute rows.

Notice these don't need any new database machinery -- they're built
entirely on the generic Repository from repository.py, unmodified.
`Repository(UserAttribute, db).get_by({"entity_id": ..., "name": ...})`
already works today because both UserAttribute and DocumentAttribute share
the same (entity_id, name, value) shape and Repository was written generic
over any model from the start.
"""

from typing import Any

from app.db.repository import Repository


def get_attribute(repo: Repository, entity_id: int, name: str, default: Any = None) -> Any:
    """Look up one attribute's value. Returns `default` if it isn't set."""
    row = repo.get_by({"entity_id": entity_id, "name": name})
    return row.value if row is not None else default


def get_all_attributes(repo: Repository, entity_id: int) -> dict[str, Any]:
    """Every attribute set on this entity, as a plain {name: value} dict --
    the shape the policy engine compares against.
    """
    rows = repo.list({"entity_id": entity_id})
    return {row.name: row.value for row in rows}


def set_attribute(repo: Repository, entity_id: int, name: str, value: Any) -> Any:
    """Create or overwrite one attribute's value. This is the "change
    access without deploying" operation -- update department here, and the
    next request that reads it (via get_all_attributes, inside the engine)
    sees the new value immediately.
    """
    existing = repo.get_by({"entity_id": entity_id, "name": name})
    if existing is not None:
        existing.value = value
        repo.db.commit()
        repo.db.refresh(existing)
        return existing
    return repo.create({"entity_id": entity_id, "name": name, "value": value})


def delete_all_attributes(repo: Repository, entity_id: int) -> None:
    """Remove every attribute row for an entity -- used when the entity
    itself is deleted, so attribute rows don't outlive what they describe.
    """
    for row in repo.list({"entity_id": entity_id}):
        repo.delete(row)
