"""The protected resource. Each route demonstrates a different shape of
ABAC check -- see engine.py for how each one is actually evaluated.

Where these used to call can_read/can_create/can_delete directly, they now
call engine.is_allowed with the resource_type/action that identifies which
Policy rows apply. Nothing about *this* file changes when a rule changes --
only the data in the policies/policy_conditions tables does.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import get_current_user
from app.database import get_db
from app.db.attributes import delete_all_attributes, get_all_attributes, set_attribute
from app.db.repositories import get_document_attribute_repository, get_document_repository
from app.db.repository import Repository
from app.engine import is_allowed
from app.environment import build_environment, get_current_time
from app.models import Document, DocumentAttribute, User
from app.schemas import DocumentCreate, DocumentOut
from sqlalchemy.orm import Session

router = APIRouter(prefix="/documents", tags=["documents"])


def _to_document_out(doc: Document, attrs: dict) -> DocumentOut:
    """Compose the response explicitly -- department/sensitivity are
    attribute rows now, not columns, so there's nothing for FastAPI to read
    directly off the ORM object.
    """
    return DocumentOut(
        id=doc.id,
        title=doc.title,
        body=doc.body,
        owner_id=doc.owner_id,
        department=attrs.get("department"),
        sensitivity=attrs.get("sensitivity"),
    )


@router.get("", response_model=list[DocumentOut])
def list_documents(
    document_repo: Repository[Document] = Depends(get_document_repository),
    doc_attr_repo: Repository[DocumentAttribute] = Depends(get_document_attribute_repository),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    now: datetime = Depends(get_current_time),
):
    """Row-level filtering: unlike RBAC's all-or-403 endpoint gate, every
    document is checked against the caller's attributes individually, so two
    users hitting this same route can see different results.
    """
    environment = build_environment(now)
    results = []
    for doc in document_repo.list():
        attrs = get_all_attributes(doc_attr_repo, doc.id)
        if is_allowed(db, user, "document", "read", attrs, environment):
            results.append(_to_document_out(doc, attrs))
    return results


@router.post("", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def create_document(
    payload: DocumentCreate,
    document_repo: Repository[Document] = Depends(get_document_repository),
    doc_attr_repo: Repository[DocumentAttribute] = Depends(get_document_attribute_repository),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    now: datetime = Depends(get_current_time),
):
    proposed_attrs = {"department": payload.department, "sensitivity": payload.sensitivity}
    environment = build_environment(now)
    if not is_allowed(db, user, "document", "create", proposed_attrs, environment):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot create a document outside your department or above your clearance",
        )
    doc = document_repo.create({"title": payload.title, "body": payload.body, "owner_id": user.id})
    set_attribute(doc_attr_repo, doc.id, "department", payload.department)
    set_attribute(doc_attr_repo, doc.id, "sensitivity", payload.sensitivity)
    return _to_document_out(doc, proposed_attrs)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: int,
    document_repo: Repository[Document] = Depends(get_document_repository),
    doc_attr_repo: Repository[DocumentAttribute] = Depends(get_document_attribute_repository),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    now: datetime = Depends(get_current_time),
):
    doc = document_repo.get(document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    attrs = get_all_attributes(doc_attr_repo, doc.id)
    environment = build_environment(now)
    if not is_allowed(db, user, "document", "delete", attrs, environment):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient clearance, or outside business hours",
        )
    delete_all_attributes(doc_attr_repo, doc.id)
    document_repo.delete(doc)
