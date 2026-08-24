"""Data-driven ABAC: attributes and rules both live as rows, not as
hardcoded columns or hardcoded Python comparisons.

Four kinds of tables here, each with one job:

Identity (`User`, `Document`) holds only what's mechanically necessary to
exist as an entity -- for `User` that's auth fields (email, password hash);
for `Document`, just title/body/owner. Nothing policy-relevant lives here
anymore. A rule should never reference a password hash, so authentication
fields and policy attributes are kept apart on purpose.

Attributes (`UserAttribute`, `DocumentAttribute`) hold the actual
policy-relevant facts as rows: (entity_id, name, value). Adding a new kind
of attribute -- department, clearance_level, hospital_id, country, anything
-- is an INSERT, not a migration. `value` is JSON so it can hold a string,
a number, or a boolean.

Rules (`Policy`, `PolicyCondition`) hold the access rules themselves as
data. A `Policy` is the "ALLOW <action> ON <resource_type> IF ..." header;
each `PolicyCondition` row is one ANDed line of that rule, comparing an
attribute (subject/resource/environment) against either another attribute
or a literal value. See app/engine.py for how these get evaluated, and
seed.py for what the three original ABAC rules look like as data.
"""

from typing import Any

from sqlalchemy import JSON, Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

# --- identity: who/what exists, nothing policy-relevant ---------------------


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String, unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String)
    body: Mapped[str] = mapped_column(String, default="")
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))


# --- attributes: the facts policies are evaluated against -------------------


class UserAttribute(Base):
    """One fact about one user: e.g. (entity_id=3, name='department', value='engineering')."""

    __tablename__ = "user_attributes"

    entity_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    name: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


class DocumentAttribute(Base):
    """One fact about one document: e.g. (entity_id=7, name='sensitivity', value=3)."""

    __tablename__ = "document_attributes"

    entity_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), primary_key=True)
    name: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


# --- rules: access policies as data, not code --------------------------------


class Policy(Base):
    """One rule header: 'ALLOW <action> on <resource_type> if every one of
    its PolicyCondition rows holds.' Multiple Policy rows for the same
    (resource_type, action) are OR'd -- ANY one of them fully matching is
    enough to grant access. See engine.is_allowed.
    """

    __tablename__ = "policies"

    id: Mapped[int] = mapped_column(primary_key=True)
    resource_type: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String)
    effect: Mapped[str] = mapped_column(String, default="ALLOW")
    description: Mapped[str] = mapped_column(String, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class PolicyCondition(Base):
    """One ANDed line of a Policy: compare `left` against `right`.

    left_source / right_source is one of "subject", "resource",
    "environment", or (right only) "literal". *_key names the attribute to
    look up (ignored for a literal). right_value holds the literal itself
    when right_source == "literal".
    """

    __tablename__ = "policy_conditions"

    id: Mapped[int] = mapped_column(primary_key=True)
    policy_id: Mapped[int] = mapped_column(ForeignKey("policies.id"))

    left_source: Mapped[str] = mapped_column(String)
    left_key: Mapped[str] = mapped_column(String)

    operator: Mapped[str] = mapped_column(String)

    right_source: Mapped[str] = mapped_column(String)
    right_key: Mapped[str | None] = mapped_column(String, nullable=True)
    right_value: Mapped[Any | None] = mapped_column(JSON, nullable=True)
