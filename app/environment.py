"""Environment attribute providers.

This used to be policies.py, and held the three rule functions
(can_read/can_create/can_delete) alongside these two. Those rules are now
data -- see app/models.py (Policy, PolicyCondition) and app/engine.py for
how they're evaluated. What's left here isn't rule logic; it's the one
thing that genuinely has to stay code: computing "environment" facts about
the current request.

Environment attributes are different in kind from subject/resource
attributes -- there's no "environment" row to look up, because there's no
persistent environment entity to attach one to. It's ambient facts about
*this* request, assembled fresh each time, the same way get_current_time()
always worked as a dependency (real clock in production, frozen in tests)
rather than a stored value.

BUSINESS_HOURS_START/END are unchanged from the original policies.py --
still plain constants, not database config. That was a deliberate choice
made earlier in this project, kept as-is here.
"""

from datetime import datetime

BUSINESS_HOURS_START = 9  # 9am
BUSINESS_HOURS_END = 18  # 6pm


def get_current_time() -> datetime:
    """A plain function dependency like get_db -- tests override it to a
    fixed time so the business-hours rule stays deterministic instead of
    depending on when the test happens to run.
    """
    return datetime.now()


def is_business_hours(now: datetime) -> bool:
    return BUSINESS_HOURS_START <= now.hour < BUSINESS_HOURS_END


def build_environment(now: datetime) -> dict:
    """Assemble the environment-attribute dict the policy engine compares
    against (see PolicyCondition rows with left_source/right_source ==
    "environment"). Add new environment facts here as they're needed --
    e.g. a future device_managed check would be one more key in this dict,
    still computed in code, since there's nothing to look up in a table.
    """
    return {"business_hours": is_business_hours(now)}
