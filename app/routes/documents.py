"""The protected resource. Each route demonstrates a different shape of
ABAC check -- see policies.py for what each one actually evaluates.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import Document, User
from app.policies import can_create, can_delete, can_read, get_current_time
from app.schemas import DocumentCreate, DocumentOut

router = APIRouter(prefix="/documents", tags=["documents"])


@router.get("", response_model=list[DocumentOut])
def list_documents(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Row-level filtering: unlike RBAC's all-or-403 endpoint gate, every
    document is checked against the caller's attributes individually, so two
    users hitting this same route can see different results.
    """
    return [doc for doc in db.query(Document).all() if can_read(user, doc)]


@router.post("", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def create_document(
    payload: DocumentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not can_create(user, payload.department, payload.sensitivity):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot create a document outside your department or above your clearance",
        )
    doc = Document(
        title=payload.title,
        body=payload.body,
        owner_id=user.id,
        department=payload.department,
        sensitivity=payload.sensitivity,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    now: datetime = Depends(get_current_time),
):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    if not can_delete(user, doc, now):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient clearance, or outside business hours",
        )
    db.delete(doc)
    db.commit()
