"""Unit tests for the generic Repository, independent of any HTTP route.

Repository is now used by six different models (User, Document,
UserAttribute, DocumentAttribute, Policy, PolicyCondition) and never
changed to accommodate any of them. These tests exercise it against three
of those directly -- User, Document, and UserAttribute -- to prove the DRY
claim concretely: one implementation, correctly reused across models with
very different shapes (identity rows vs. attribute rows).
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.db.repository import Repository
from app.models import Document, User, UserAttribute

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(autouse=True)
def _tables():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def db():
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


def test_create_and_get(db):
    users = Repository(User, db)
    created = users.create({"email": "dana@example.com", "hashed_password": "hashed"})
    assert created.id is not None

    fetched = users.get(created.id)
    assert fetched is not None
    assert fetched.email == "dana@example.com"


def test_get_by_returns_none_when_no_match(db):
    users = Repository(User, db)
    assert users.get_by({"email": "nobody@example.com"}) is None


def test_get_by_matches_on_filters(db):
    users = Repository(User, db)
    users.create({"email": "erin@example.com", "hashed_password": "hashed"})
    found = users.get_by({"email": "erin@example.com"})
    assert found is not None
    assert found.email == "erin@example.com"


def test_list_with_and_without_filters(db):
    documents = Repository(Document, db)
    documents.create({"title": "A", "body": "", "owner_id": 1})
    documents.create({"title": "B", "body": "", "owner_id": 1})

    assert len(documents.list()) == 2
    matching = documents.list({"title": "A"})
    assert [d.title for d in matching] == ["A"]


def test_delete_removes_the_row(db):
    documents = Repository(Document, db)
    doc = documents.create({"title": "C", "body": "", "owner_id": 1})
    documents.delete(doc)
    assert documents.get(doc.id) is None


def test_same_class_works_for_two_different_models(db):
    """The DRY claim, made concrete: no per-model subclass was written, yet
    both repositories behave correctly and independently.
    """
    users = Repository(User, db)
    documents = Repository(Document, db)

    user = users.create({"email": "frank@example.com", "hashed_password": "hashed"})
    doc = documents.create({"title": "D", "body": "", "owner_id": user.id})

    assert users.get(user.id).email == "frank@example.com"
    assert documents.get(doc.id).title == "D"


def test_same_class_also_works_for_the_attribute_table_shape(db):
    """A third, structurally different model -- (entity_id, name, value)
    rows instead of an identity row -- through the same unmodified class.
    This is the shape engine.py and attributes.py depend on.
    """
    user = Repository(User, db).create({"email": "grace@example.com", "hashed_password": "hashed"})
    attrs = Repository(UserAttribute, db)

    attrs.create({"entity_id": user.id, "name": "department", "value": "engineering"})
    attrs.create({"entity_id": user.id, "name": "clearance_level", "value": 2})

    department = attrs.get_by({"entity_id": user.id, "name": "department"})
    assert department is not None
    assert department.value == "engineering"

    all_attrs = attrs.list({"entity_id": user.id})
    assert {a.name for a in all_attrs} == {"department", "clearance_level"}
