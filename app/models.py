"""ABAC data model.

Note what's missing compared to the RBAC project: no Role table, no
Permission table, no join tables. In ABAC, access isn't decided by which
named bundle a user belongs to -- it's decided by evaluating raw attributes
on the subject (User) and the resource (Document) at request time. Those
attributes just live as plain columns.
"""

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String, unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String)

    # --- attributes used by policy checks ---
    department: Mapped[str] = mapped_column(String)
    clearance_level: Mapped[int] = mapped_column(Integer)


class Document(Base):
    """The protected resource. Every field below except id/title/body/owner_id
    exists to be checked by a policy, not just to store data.
    """

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String)
    body: Mapped[str] = mapped_column(String, default="")
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))

    # --- attributes used by policy checks ---
    department: Mapped[str] = mapped_column(String)
    sensitivity: Mapped[int] = mapped_column(Integer)
