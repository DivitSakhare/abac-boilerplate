"""Per-model repositories.

These are thin instantiations of the generic `Repository`, not
reimplementations -- each function exists only to give FastAPI's dependency
injection a typed, named thing to inject. All the actual query/create/delete
logic lives in one place: repository.py.

Six models now share this one generic class: User, Document (identity),
UserAttribute, DocumentAttribute (attribute rows), and Policy,
PolicyCondition (rule rows) -- none of them needed Repository itself to
change.
"""

from fastapi import Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.db.repository import Repository
from app.models import Document, DocumentAttribute, Policy, PolicyCondition, User, UserAttribute


def get_user_repository(db: Session = Depends(get_db)) -> Repository[User]:
    return Repository(User, db)


def get_document_repository(db: Session = Depends(get_db)) -> Repository[Document]:
    return Repository(Document, db)


def get_user_attribute_repository(db: Session = Depends(get_db)) -> Repository[UserAttribute]:
    return Repository(UserAttribute, db)


def get_document_attribute_repository(db: Session = Depends(get_db)) -> Repository[DocumentAttribute]:
    return Repository(DocumentAttribute, db)


def get_policy_repository(db: Session = Depends(get_db)) -> Repository[Policy]:
    return Repository(Policy, db)


def get_policy_condition_repository(db: Session = Depends(get_db)) -> Repository[PolicyCondition]:
    return Repository(PolicyCondition, db)
