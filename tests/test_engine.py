"""Unit tests for the policy engine (app/engine.py) directly -- no HTTP
layer, no seed.py. These construct Policy/PolicyCondition rows by hand to
pin down exactly how the interpreter behaves: AND within a policy, OR
across policies, default-deny, and each attribute source (subject,
resource, environment, literal).
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.db.repository import Repository
from app.engine import is_allowed
from app.models import Policy, PolicyCondition, User, UserAttribute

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


def _make_user(db, **attrs):
    user = Repository(User, db).create({"email": f"{id(attrs)}@example.com", "hashed_password": "x"})
    attr_repo = Repository(UserAttribute, db)
    for name, value in attrs.items():
        attr_repo.create({"entity_id": user.id, "name": name, "value": value})
    return user


def _add_policy(db, resource_type, action, conditions, effect="ALLOW", is_active=True):
    policy = Repository(Policy, db).create(
        {"resource_type": resource_type, "action": action, "effect": effect, "is_active": is_active}
    )
    cond_repo = Repository(PolicyCondition, db)
    for left_source, left_key, operator, right_source, right_key, right_value in conditions:
        cond_repo.create(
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
    return policy


def test_no_matching_policy_denies_by_default(db):
    user = _make_user(db, department="engineering")
    assert is_allowed(db, user, "document", "read", {"department": "engineering"}) is False


def test_single_condition_policy_grants_when_it_holds(db):
    user = _make_user(db, department="engineering")
    _add_policy(db, "document", "read", [("subject", "department", "==", "resource", "department", None)])
    assert is_allowed(db, user, "document", "read", {"department": "engineering"}) is True
    assert is_allowed(db, user, "document", "read", {"department": "finance"}) is False


def test_all_conditions_in_one_policy_must_hold_and(db):
    user = _make_user(db, department="engineering", clearance_level=1)
    _add_policy(
        db,
        "document",
        "create",
        [
            ("subject", "department", "==", "resource", "department", None),
            ("subject", "clearance_level", ">=", "resource", "sensitivity", None),
        ],
    )
    # department matches, but clearance too low -> AND fails
    assert is_allowed(db, user, "document", "create", {"department": "engineering", "sensitivity": 3}) is False
    # both hold -> AND passes
    assert is_allowed(db, user, "document", "create", {"department": "engineering", "sensitivity": 1}) is True


def test_two_policies_for_same_action_are_ord(db):
    user = _make_user(db, department="finance", clearance_level=3)
    _add_policy(db, "document", "read", [("subject", "department", "==", "resource", "department", None)])
    _add_policy(db, "document", "read", [("subject", "clearance_level", ">=", "resource", "sensitivity", None)])

    # wrong department, but clearance covers it -> second policy grants
    assert is_allowed(db, user, "document", "read", {"department": "engineering", "sensitivity": 2}) is True
    # neither condition holds -> denied
    low_clearance_user = _make_user(db, department="finance", clearance_level=0)
    assert is_allowed(db, low_clearance_user, "document", "read", {"department": "engineering", "sensitivity": 5}) is False


def test_literal_comparison(db):
    user = _make_user(db, role="doctor")
    _add_policy(db, "document", "read", [("subject", "role", "==", "literal", None, "doctor")])
    assert is_allowed(db, user, "document", "read", {}) is True

    other = _make_user(db, role="nurse")
    assert is_allowed(db, other, "document", "read", {}) is False


def test_environment_attribute_comparison(db):
    user = _make_user(db, clearance_level=5)
    _add_policy(
        db,
        "document",
        "delete",
        [("environment", "business_hours", "==", "literal", None, True)],
    )
    assert is_allowed(db, user, "document", "delete", {}, {"business_hours": True}) is True
    assert is_allowed(db, user, "document", "delete", {}, {"business_hours": False}) is False


def test_missing_attribute_fails_closed_not_open(db):
    """A condition referencing an attribute nobody ever set should deny,
    not accidentally pass because None == None.
    """
    user = _make_user(db)  # no department attribute set at all
    _add_policy(db, "document", "read", [("subject", "department", "==", "resource", "department", None)])
    assert is_allowed(db, user, "document", "read", {"department": "engineering"}) is False


def test_inactive_policy_is_ignored(db):
    user = _make_user(db, department="engineering")
    _add_policy(
        db,
        "document",
        "read",
        [("subject", "department", "==", "resource", "department", None)],
        is_active=False,
    )
    assert is_allowed(db, user, "document", "read", {"department": "engineering"}) is False


def test_non_allow_effect_never_grants(db):
    """Only effect == 'ALLOW' policies are consulted -- there's no
    deny-override logic here, but a DENY-labeled policy still shouldn't
    accidentally grant access just because its conditions hold.
    """
    user = _make_user(db, department="engineering")
    _add_policy(
        db,
        "document",
        "read",
        [("subject", "department", "==", "resource", "department", None)],
        effect="DENY",
    )
    assert is_allowed(db, user, "document", "read", {"department": "engineering"}) is False
