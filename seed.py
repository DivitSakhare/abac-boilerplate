"""Seed demo users and documents.

Run with: python seed.py

Three users with different department/clearance combinations, and three
documents spread across departments and sensitivity levels, chosen so the
interesting ABAC cases actually show up (same-department access,
cross-department access unlocked by clearance, cross-department access
blocked by insufficient clearance).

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
from app.models import Document, User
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


def seed():
    db = SessionLocal()
    try:
        users_by_email = {}
        for email, password, department, clearance in USERS:
            user = db.query(User).filter(User.email == email).first()
            if user is None:
                user = User(
                    email=email,
                    hashed_password=hash_password(password),
                    department=department,
                    clearance_level=clearance,
                )
                db.add(user)
                db.flush()
            users_by_email[email] = user
        db.commit()

        for title, department, sensitivity, owner_email in DOCUMENTS:
            exists = db.query(Document).filter(Document.title == title).first()
            if exists is None:
                db.add(
                    Document(
                        title=title,
                        body=f"Demo content for {title}.",
                        owner_id=users_by_email[owner_email].id,
                        department=department,
                        sensitivity=sensitivity,
                    )
                )
        db.commit()

        print("Seeded demo users:")
        for email, password, department, clearance in USERS:
            print(f"  {email} / {password}  -> department={department}, clearance={clearance}")
        print("Seeded demo documents:")
        for title, department, sensitivity, owner_email in DOCUMENTS:
            print(f"  '{title}'  -> department={department}, sensitivity={sensitivity}, owner={owner_email}")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
