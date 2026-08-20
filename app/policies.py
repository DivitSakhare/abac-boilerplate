"""ABAC enforcement point.

Compare this file to rbac-boilerplate's `rbac.py`. There, "can this user do
X" was answered by looking up permissions attached to roles. Here, there
are no roles at all -- each rule is a plain function that reads attributes
off the subject (User) and the resource (Document) and returns True/False.
That's the whole idea of ABAC: policies are *evaluated per request* against
whatever attributes are present, instead of being pre-assigned via a role.

Three rules, one per endpoint in routes/documents.py, each checking a
different combination of attributes:

- can_read     -- subject + resource   (same department, OR cleared high enough)
- can_create   -- subject + proposed resource (must create in your own
                  department, and can't set sensitivity above your own clearance)
- can_delete   -- subject + resource + environment (clearance high enough,
                  AND only during business hours)
"""

from datetime import datetime

from app.models import Document, User

BUSINESS_HOURS_START = 9   # 9am
BUSINESS_HOURS_END = 18    # 6pm


def get_current_time() -> datetime:
    """The 'environment' attribute source. A plain function dependency like
    get_db -- tests override it to a fixed time so the business-hours rule
    stays deterministic instead of depending on when the test happens to run.
    """
    return datetime.now()


def is_business_hours(now: datetime) -> bool:
    return BUSINESS_HOURS_START <= now.hour < BUSINESS_HOURS_END


def can_read(user: User, document: Document) -> bool:
    """Same department, or cleared high enough to see across departments."""
    return user.department == document.department or user.clearance_level >= document.sensitivity


def can_create(user: User, department: str, sensitivity: int) -> bool:
    """Can only create documents in your own department, and can't stamp a
    document with a sensitivity above your own clearance -- otherwise anyone
    could create a "top secret" document nobody (including themselves) is
    supposed to be able to make.
    """
    return user.department == department and user.clearance_level >= sensitivity


def can_delete(user: User, document: Document, now: datetime) -> bool:
    """The strictest rule: subject, resource, AND environment all have to
    line up. Deleting is irreversible, so it demands more than reading does.
    """
    return user.clearance_level >= document.sensitivity and is_business_hours(now)
