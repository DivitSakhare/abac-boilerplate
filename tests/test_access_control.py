"""Integration tests for the ABAC enforcement layer.

Runs against an isolated in-memory SQLite database (not the on-disk abac.db
that seed.py produces), seeded with the same three users described there:
  - alice: engineering, clearance 3 (high)
  - bob:   engineering, clearance 1 (low)
  - carol: finance,     clearance 2 (medium)
and three documents:
  - "Engineering Onboarding":  engineering, sensitivity 1
  - "Engineering Architecture": engineering, sensitivity 3
  - "Finance Report":          finance,     sensitivity 2
"""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Document, User
from app.policies import get_current_time
from app.security import hash_password

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(scope="module", autouse=True)
def seeded_db():
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        alice = User(
            email="alice@example.com",
            hashed_password=hash_password("password123"),
            department="engineering",
            clearance_level=3,
        )
        bob = User(
            email="bob@example.com",
            hashed_password=hash_password("password123"),
            department="engineering",
            clearance_level=1,
        )
        carol = User(
            email="carol@example.com",
            hashed_password=hash_password("password123"),
            department="finance",
            clearance_level=2,
        )
        db.add_all([alice, bob, carol])
        db.flush()

        db.add_all(
            [
                Document(
                    title="Engineering Onboarding",
                    body="...",
                    owner_id=bob.id,
                    department="engineering",
                    sensitivity=1,
                ),
                Document(
                    title="Engineering Architecture",
                    body="...",
                    owner_id=alice.id,
                    department="engineering",
                    sensitivity=3,
                ),
                Document(
                    title="Finance Report",
                    body="...",
                    owner_id=carol.id,
                    department="finance",
                    sensitivity=2,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def frozen_time():
    """Override the environment-attribute dependency to a fixed time, then
    restore the default (wall-clock) behavior afterward.
    """
    holder = {}

    def _freeze(dt: datetime):
        holder["dt"] = dt
        app.dependency_overrides[get_current_time] = lambda: holder["dt"]

    yield _freeze
    del app.dependency_overrides[get_current_time]


def login(client, email, password="password123"):
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def titles(response):
    return {doc["title"] for doc in response.json()}


def test_same_department_always_readable(client):
    """bob (engineering, low clearance) can read both engineering documents
    regardless of their sensitivity, purely because he's in that department.
    """
    token = login(client, "bob@example.com")
    r = client.get("/documents", headers=auth(token))
    assert r.status_code == 200
    assert {"Engineering Onboarding", "Engineering Architecture"} <= titles(r)


def test_cross_department_read_gated_by_clearance(client):
    """The finance document (sensitivity 2) is cross-department for everyone
    outside finance. bob (clearance 1) can't see it; alice (clearance 3) can.
    """
    bob_token = login(client, "bob@example.com")
    bob_titles = titles(client.get("/documents", headers=auth(bob_token)))
    assert "Finance Report" not in bob_titles

    alice_token = login(client, "alice@example.com")
    alice_titles = titles(client.get("/documents", headers=auth(alice_token)))
    assert "Finance Report" in alice_titles


def test_create_scoped_to_own_department_and_clearance(client):
    token = login(client, "bob@example.com")

    # own department, within clearance -> allowed
    r = client.post(
        "/documents",
        json={"title": "Bob's note", "department": "engineering", "sensitivity": 1},
        headers=auth(token),
    )
    assert r.status_code == 201, r.text

    # wrong department -> denied, even though sensitivity is fine
    r = client.post(
        "/documents",
        json={"title": "Sneaky finance doc", "department": "finance", "sensitivity": 1},
        headers=auth(token),
    )
    assert r.status_code == 403

    # own department, but sensitivity above bob's own clearance -> denied
    r = client.post(
        "/documents",
        json={"title": "Too sensitive", "department": "engineering", "sensitivity": 3},
        headers=auth(token),
    )
    assert r.status_code == 403


def test_delete_requires_sufficient_clearance(client, frozen_time):
    frozen_time(datetime(2026, 1, 5, 10, 0))  # a Monday, 10am -- business hours

    r = client.post(
        "/documents",
        json={"title": "Delete-me finance doc", "department": "finance", "sensitivity": 2},
        headers=auth(login(client, "carol@example.com")),
    )
    doc_id = r.json()["id"]

    bob_token = login(client, "bob@example.com")
    denied = client.delete(f"/documents/{doc_id}", headers=auth(bob_token))
    assert denied.status_code == 403  # bob's clearance (1) < document sensitivity (2)

    alice_token = login(client, "alice@example.com")
    allowed = client.delete(f"/documents/{doc_id}", headers=auth(alice_token))
    assert allowed.status_code == 204  # alice's clearance (3) covers it


def test_delete_requires_business_hours(client, frozen_time):
    r = client.post(
        "/documents",
        json={"title": "Late-night delete target", "department": "engineering", "sensitivity": 1},
        headers=auth(login(client, "bob@example.com")),
    )
    doc_id = r.json()["id"]
    alice_token = login(client, "alice@example.com")

    frozen_time(datetime(2026, 1, 5, 22, 0))  # 10pm -- outside business hours
    denied = client.delete(f"/documents/{doc_id}", headers=auth(alice_token))
    assert denied.status_code == 403

    frozen_time(datetime(2026, 1, 5, 10, 0))  # 10am -- business hours
    allowed = client.delete(f"/documents/{doc_id}", headers=auth(alice_token))
    assert allowed.status_code == 204
