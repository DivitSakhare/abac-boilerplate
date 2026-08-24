"""Generic repository: the CRUD shape written once, reused by every model.

Before this file existed, `auth.py` and `routes/documents.py` each wrote
their own `db.query(...)` / `db.add(); db.commit(); db.refresh()` calls
directly. That was fine with two models, but the "find one by a field" and
"create and return it" patterns were already duplicated between User and
Document -- word for word, just aimed at a different table. Adding a third
model the old way would have meant copy-pasting that shape a third time.

This class holds that shape once. `Repository(User, db)` and
`Repository(Document, db)` are the *same class*, parameterized by which
SQLAlchemy model they operate on -- not two separate implementations.
A future model costs one line (see `repositories.py`), not a new set of
functions.

RORO (Receive an Object, Return an Object): every method here takes a
single object in -- a dict of fields to set, or a dict of filters to match
-- and returns a single object out: a model instance, `None`, or a list of
instances. Never a long positional argument list. This mirrors the
discipline the Pydantic schemas already apply at the API boundary; RORO
just carries it down into the database boundary too.
"""

from typing import Any, Generic, TypeVar

from sqlalchemy.orm import Session

ModelType = TypeVar("ModelType")


class Repository(Generic[ModelType]):
    """Generic CRUD over a single SQLAlchemy model."""

    def __init__(self, model: type[ModelType], db: Session):
        self.model = model
        self.db = db

    def get(self, id: int) -> ModelType | None:
        """Fetch by primary key. Returns None if not found."""
        return self.db.get(self.model, id)

    def get_by(self, filters: dict[str, Any]) -> ModelType | None:
        """Fetch the first row matching every field in `filters`.

        e.g. get_by({"email": "bob@example.com"})
        """
        query = self.db.query(self.model)
        for field, value in filters.items():
            query = query.filter(getattr(self.model, field) == value)
        return query.first()

    def list(self, filters: dict[str, Any] | None = None) -> list[ModelType]:
        """Fetch every row, optionally narrowed by `filters` (same shape as get_by)."""
        query = self.db.query(self.model)
        for field, value in (filters or {}).items():
            query = query.filter(getattr(self.model, field) == value)
        return query.all()

    def create(self, data: dict[str, Any]) -> ModelType:
        """Build a new row from `data`, persist it, and return the row."""
        instance = self.model(**data)
        self.db.add(instance)
        self.db.commit()
        self.db.refresh(instance)
        return instance

    def delete(self, instance: ModelType) -> None:
        """Delete an already-fetched instance."""
        self.db.delete(instance)
        self.db.commit()
