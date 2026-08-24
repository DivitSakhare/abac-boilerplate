"""Seed demo users, documents, their attributes, and the access rules
themselves -- all as data now, not Python code.

Run with: python seed.py

Same three users and three documents as before. What's new: their
department/clearance_level/sensitivity are inserted as attribute rows
instead of set as columns, and the three original ABAC rules (can_read,
can_create, can_delete) are inserted as Policy + PolicyCondition rows
instead of existing as Python functions. The access behavior this produces
is identical to before -- this is the same rule set, just expressed as
data. See app/engine.py for how these rows get evaluated, and
CODE_WALKTHROUGH.md for the full mapping.

Password is "password123" for all of them:
  - alice@example.com  -> engineering, clearance 3 (high)
  - bob@example.com    -> engineering, clearance 1 (low)
  - carol@example.com  -> finance,     clearance 2 (medium)

Documents:
  - "Engineering Onboarding"  -> engineering, sensitivity 1 (low), owned by bob
  - "Engineering Architecture" -> engineering, sensitivity 3 (high), owned by alice
  - "Finance Report"          -> finance,     sensitivity 2 (medium), owned by carol
"""

from app.database import Base, SessionLocal, engine
from app.db.attributes import set_attribute
from app.db.repository import Repository
from app.models import Document, DocumentAttribute, Policy, PolicyCondition, User, UserAttribute
from app.security import hash_password

Base.metadata.create_all(bind=engine)

USERS = [
    ("alice@example.com", "password123", "engineering", 3),
    ("bob@example.com", "password123", "engineering", 1),
    ("carol@example.com", "password123", "finance", 2),
]

DOCUMENTS = [
    # title, department, sensitivity, owner_email
    ("Engineering Onboarding", "engineering", 1, "bob@example.com"),
    ("Engineering Architecture", "engineering", 3, "alice@example.com"),
    ("Finance Report", "finance", 2, "carol@example.com"),
]

# Each entry: (resource_type, action, description, [conditions]).
# A condition is (left_source, left_key, operator, right_source, right_key_or_None, right_value_or_None).
# Multiple policies for the same (resource_type, action) are OR'd by the
# engine -- that's how can_read's original "same department OR cleared
# high enough" becomes two single-condition policies instead of one.
POLICIES = [
    (
        "document",
        "read",
        "Same department can always read",
        [("subject", "department", "==", "resource", "department", None)],
    ),
    (
        "document",
        "read",
        "Sufficient clearance can read across departments",
        [("subject", "clearance_level", ">=", "resource", "sensitivity", None)],
    ),
    (
        "document",
        "create",
        "Can only create in your own department, within your own clearance",
        [
            ("subject", "department", "==", "resource", "department", None),
            ("subject", "clearance_level", ">=", "resource", "sensitivity", None),
        ],
    ),
    (
        "document",
        "delete",
        "Deleting requires clearance AND business hours",
        [
            ("subject", "clearance_level", ">=", "resource", "sensitivity", None),
            ("environment", "business_hours", "==", "literal", None, True),
        ],
    ),
]


def seed():
    db = SessionLocal()
    try:
        user_repo = Repository(User, db)
        user_attr_repo = Repository(UserAttribute, db)
        doc_repo = Repository(Document, db)
        doc_attr_repo = Repository(DocumentAttribute, db)
        policy_repo = Repository(Policy, db)
        condition_repo = Repository(PolicyCondition, db)

        users_by_email = {}
        for email, password, department, clearance in USERS:
            user = user_repo.get_by({"email": email})
            if user is None:
                user = user_repo.create({"email": email, "hashed_password": hash_password(password)})
            set_attribute(user_attr_repo, user.id, "department", department)
            set_attribute(user_attr_repo, user.id, "clearance_level", clearance)
            users_by_email[email] = user

        for title, department, sensitivity, owner_email in DOCUMENTS:
            doc = doc_repo.get_by({"title": title})
            if doc is None:
                doc = doc_repo.create(
                    {
                        "title": title,
                        "body": f"Demo content for {title}.",
                        "owner_id": users_by_email[owner_email].id,
                    }
                )
            set_attribute(doc_attr_repo, doc.id, "department", department)
            set_attribute(doc_attr_repo, doc.id, "sensitivity", sensitivity)

        for resource_type, action, description, conditions in POLICIES:
            policy = policy_repo.get_by({"resource_type": resource_type, "action": action, "description": description})
            if policy is None:
                policy = policy_repo.create(
                    {
                        "resource_type": resource_type,
                        "action": action,
                        "effect": "ALLOW",
                        "description": description,
                        "is_active": True,
                    }
                )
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

        print("Seeded demo users:")
        for email, password, department, clearance in USERS:
            print(f"  {email} / {password}  -> department={department}, clearance={clearance}")
        print("Seeded demo documents:")
        for title, department, sensitivity, owner_email in DOCUMENTS:
            print(f"  '{title}'  -> department={department}, sensitivity={sensitivity}, owner={owner_email}")
        print("Seeded access policies:")
        for resource_type, action, description, _ in POLICIES:
            print(f"  [{resource_type}/{action}] {description}")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
