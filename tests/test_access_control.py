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

These are the exact same five test scenarios as before the policy-engine
rewrite, asserting the exact same outcomes. That's deliberate: the point of
this rewrite was that WHERE the rules live changed, not what they decide.
The only structural difference from before is `seeded_db` now inserts
attribute rows and Policy/PolicyCondition rows instead of setting columns.
"""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.db.attributes import set_attribute
from app.db.repository import Repository
from app.environment import get_current_time
from app.main import app
from app.models import Document, DocumentAttribute, Policy, PolicyCondition, User, UserAttribute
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

# Same rule set as seed.py -- see that file for why the read rule is two
# separate policies (representing the original "OR") instead of one.
POLICIES = [
    (
        "document",
        "read",
        "same-department",
        [("subject", "department", "==", "resource", "department", None)],
    ),
    (
        "document",
        "read",
        "sufficient-clearance",
        [("subject", "clearance_level", ">=", "resource", "sensitivity", None)],
    ),
    (
        "document",
        "create",
        "create-own-department-within-clearance",
        [
            ("subject", "department", "==", "resource", "department", None),
            ("subject", "clearance_level", ">=", "resource", "sensitivity", None),
        ],
    ),
    (
        "document",
        "delete",
        "delete-clearance-and-business-hours",
        [
            ("subject", "clearance_level", ">=", "resource", "sensitivity", None),
            ("environment", "business_hours", "==", "literal", None, True),
        ],
    ),
]


@pytest.fixture(scope="module", autouse=True)
def seeded_db():
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        user_repo = Repository(User, db)
        user_attr_repo = Repository(UserAttribute, db)
        doc_repo = Repository(Document, db)
        doc_attr_repo = Repository(DocumentAttribute, db)
        policy_repo = Repository(Policy, db)
        condition_repo = Repository(PolicyCondition, db)

        users = {
            "alice@example.com": ("engineering", 3),
            "bob@example.com": ("engineering", 1),
            "carol@example.com": ("finance", 2),
        }
        user_ids = {}
        for email, (department, clearance) in users.items():
            user = user_repo.create({"email": email, "hashed_password": hash_password("password123")})
            set_attribute(user_attr_repo, user.id, "department", department)
            set_attribute(user_attr_repo, user.id, "clearance_level", clearance)
            user_ids[email] = user.id

        documents = [
            ("Engineering Onboarding", "engineering", 1, "bob@example.com"),
            ("Engineering Architecture", "engineering", 3, "alice@example.com"),
            ("Finance Report", "finance", 2, "carol@example.com"),
        ]
        for title, department, sensitivity, owner_email in documents:
            doc = doc_repo.create({"title": title, "body": "...", "owner_id": user_ids[owner_email]})
            set_attribute(doc_attr_repo, doc.id, "department", department)
            set_attribute(doc_attr_repo, doc.id, "sensitivity", sensitivity)

        for resource_type, action, _description, conditions in POLICIES:
            policy = policy_repo.create({"resource_type": resource_type, "action": action, "effect": "ALLOW"})
            for left_source, left_key, operator, right_source, right_key, right_value in conditions:
                condition_repo.create(
                    {
                        "policy_id": policy.id,
                        "left_source": left_source,
                        "left_key": left_key,
                        "operator": operator,
                        "right_source": right_source,
                        "right_key": right_key,
                        "right_value": right_value,
                    }
                )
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
