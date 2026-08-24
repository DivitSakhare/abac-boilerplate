"""The policy engine: evaluates ALLOW rules stored as data (Policy +
PolicyCondition rows) instead of hardcoded Python comparisons.

This replaces what used to be policies.py's can_read/can_create/can_delete.
Where those were three separate functions, each hardcoding which attributes
to compare, this is one function that reads whichever rules happen to be
stored for a given (resource_type, action) and evaluates them generically.
Adding a new rule -- or a whole new resource type -- means inserting
Policy/PolicyCondition rows (see seed.py for exactly what the three
original ABAC rules look like as data); this file doesn't change.

The trade being made here, worth stating plainly: every attribute value
flows through this as untyped JSON, so a `>=` comparison between a string
and a number fails at evaluation time rather than being caught by the
database schema the way a typed Integer column would catch it. That's the
real cost of rules being editable without a deploy.
"""

import operator as op
from typing import Any

from sqlalchemy.orm import Session

from app.db.attributes import get_all_attributes
from app.db.repository import Repository
from app.models import DocumentAttribute, Policy, PolicyCondition, User, UserAttribute

_OPERATORS = {
    "==": op.eq,
    "!=": op.ne,
    ">=": op.ge,
    "<=": op.le,
    ">": op.gt,
    "<": op.lt,
}


def _resolve(
    source: str,
    key: str | None,
    literal: Any,
    subject_attrs: dict[str, Any],
    resource_attrs: dict[str, Any],
    environment: dict[str, Any],
) -> Any:
    if source == "literal":
        return literal
    if source == "subject":
        return subject_attrs.get(key)
    if source == "resource":
        return resource_attrs.get(key)
    if source == "environment":
        return environment.get(key)
    raise ValueError(f"Unknown attribute source: {source!r}")


def _condition_holds(
    condition: PolicyCondition,
    subject_attrs: dict[str, Any],
    resource_attrs: dict[str, Any],
    environment: dict[str, Any],
) -> bool:
    left = _resolve(condition.left_source, condition.left_key, None, subject_attrs, resource_attrs, environment)
    right = _resolve(
        condition.right_source, condition.right_key, condition.right_value, subject_attrs, resource_attrs, environment
    )
    # An attribute that was never set resolves to None -- treat that as "the
    # condition can't be evaluated," not as a coincidental match, so a typo'd
    # or missing attribute fails closed instead of silently passing.
    if left is None or right is None:
        return False
    compare = _OPERATORS[condition.operator]
    try:
        return bool(compare(left, right))
    except TypeError:
        # e.g. comparing a string to a number with >= -- the untyped-JSON
        # cost mentioned above. Fail closed rather than raising into a 500.
        return False


def is_allowed(
    db: Session,
    user: User,
    resource_type: str,
    action: str,
    resource_attrs: dict[str, Any],
    environment: dict[str, Any] | None = None,
) -> bool:
    """True if ANY active ALLOW policy for (resource_type, action) has every
    one of its conditions hold. Default deny: no matching policy -> False.

    `resource_attrs` is passed in directly (rather than looked up from an
    entity_id) so this works both for an existing resource (attributes
    fetched from the database) and a proposed one that doesn't have a row
    yet (e.g. a create request, checked against the payload).
    """
    environment = environment or {}
    subject_attrs = get_all_attributes(Repository(UserAttribute, db), user.id)

    policy_repo = Repository(Policy, db)
    condition_repo = Repository(PolicyCondition, db)

    policies = [
        p
        for p in policy_repo.list({"resource_type": resource_type, "action": action})
        if p.is_active and p.effect == "ALLOW"
    ]
    for policy in policies:
        conditions = condition_repo.list({"policy_id": policy.id})
        if conditions and all(_condition_holds(c, subject_attrs, resource_attrs, environment) for c in conditions):
            return True
    return False


def resource_attrs_for(db: Session, document_id: int) -> dict[str, Any]:
    """Convenience: fetch an existing document's attributes in the shape
    is_allowed expects. Thin wrapper so routes don't need to know about
    Repository/DocumentAttribute directly.
    """
    return get_all_attributes(Repository(DocumentAttribute, db), document_id)
