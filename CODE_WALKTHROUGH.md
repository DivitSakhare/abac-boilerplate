# ABAC Boilerplate — Code Walkthrough & Manager Q&A

This is your study copy. Read section 1 first even if you're tempted to skip to the code.

## 1. The idea, in one paragraph

RBAC answers "what can this user do" by asking which roles they hold. ABAC answers it differently:
it looks at *attributes* — plain facts about the user and the thing they're trying to touch — and
runs a rule against them, fresh, on every request. This branch takes that one step further than the
original version of this project: not just the *attributes* but the *rules themselves* live as data
in the database, not as hardcoded Python functions. Adding a new attribute, or a whole new access
rule, is an `INSERT`, not a code change. Everything else in this project — auth, database wiring,
routing — is unchanged plumbing around that one core idea.

## 2. How to run it

```bash
cd abac-boilerplate
uv sync --group dev
uv run python seed.py
uv run uvicorn app.main:app --reload
```

Open **http://localhost:8000/docs**. Log in as `bob@example.com` / `password123`, authorize with
the token, call `GET /documents` — two documents. Log in as `alice@example.com` instead — three.
Same endpoint, same code path, different results, because the two users have different attributes
and the engine reads them fresh every time.

To run against PostgreSQL instead of SQLite, see the README's "Using PostgreSQL instead of SQLite"
section — nothing in the code changes, only `DATABASE_URL`.

To run the automated tests:

```bash
uv run pytest
```

## 3. File-by-file walkthrough

In the order data flows through the app, not alphabetical.

### `app/database.py` — unchanged

One SQLAlchemy `engine`, a `SessionLocal` factory, `get_db()`. Nothing about this rewrite touched
how the database connection itself works.

### `app/models.py` — four kinds of tables, each with one job

This is the file that actually changed shape. Compare it to what it looked like before this
branch: `User` and `Document` used to carry `department`/`clearance_level`/`sensitivity` directly as
columns. Now they carry only what's mechanically necessary to exist — auth fields for `User`,
title/body/owner for `Document`. Nothing policy-relevant lives on them anymore.

Two new tables per entity hold what used to be columns: `UserAttribute` and `DocumentAttribute`,
both shaped `(entity_id, name, value)` with `value` as JSON. `(user 3, "department", "engineering")`
is a row, not a column. That's what makes adding `country` or `hospital_id` later an `INSERT`
instead of a migration.

The genuinely new idea: `Policy` and `PolicyCondition`. A `Policy` row is a header — "ALLOW `read`
on `document` if..." — and each `PolicyCondition` row belonging to it is one ANDed line: compare an
attribute (`left_source`/`left_key`) against another attribute or a literal
(`right_source`/`right_key`/`right_value`) using an operator (`==`, `>=`, etc.). Multiple `Policy`
rows for the same `(resource_type, action)` are OR'd — that's how the original "same department OR
sufficient clearance" read rule becomes two single-condition policies instead of one two-condition
one. See `seed.py` for exactly what rows the three original rules turn into.

### `app/schemas.py` — unchanged

`UserCreate`, `DocumentCreate`, and friends still have exactly the same fields
(`department`, `clearance_level`, `sensitivity`) they always did. This is worth noticing: the public
API contract didn't change at all. A client of this API can't tell the difference between this
version and the one before it — only what's underneath changed.

### `app/security.py` and `app/auth.py` — mostly unchanged, one real difference

Password hashing, JWT issuing/decoding, `HTTPBearer` login — identical to before. The one thing
that had to change: `register()` and `me()` used to return the `User` ORM object directly and let
FastAPI read `department`/`clearance_level` straight off it. Since those aren't columns anymore,
both routes now explicitly fetch the attribute rows and build the response by hand
(`_to_user_out`). `get_current_user` itself didn't need to change — it only ever needed identity
(email), never attributes.

### `app/environment.py` — what used to be policies.py, narrowed to one job

This file used to hold `can_read`/`can_create`/`can_delete` too. Now it holds only
`BUSINESS_HOURS_START`/`END`, `get_current_time()`, and `is_business_hours()` — unchanged from
before, deliberately (kept as plain constants, not moved into the database, per an earlier decision
on this project). Environment attributes are a genuinely different case from subject/resource
attributes: there's no persistent "environment" entity to attach a row to, so they're assembled
fresh each request in code — the same way `get_current_time()` always worked as a dependency (real
clock in production, frozen in tests) rather than a stored value. `build_environment(now)` is the
one new thing here: it's the dict the engine compares `environment.*` conditions against.

### `app/engine.py` — the enforcement point now

This replaces `can_read`/`can_create`/`can_delete`. Where those were three functions, each
hardcoding which attributes to compare, this is one function — `is_allowed(db, user, resource_type,
action, resource_attrs, environment)` — that finds whichever `Policy` rows exist for this
`(resource_type, action)`, evaluates each one's conditions, and grants access if *any* policy's
conditions *all* hold. No matching policy → denied by default. Nothing in this file needs to change
when a rule changes; only the data does.

Worth reading `_condition_holds` closely: it treats a missing attribute (nobody ever set it) as an
automatic fail, not a coincidental pass — a condition can't "accidentally" succeed just because
both sides are `None`. And a `TypeError` from comparing incompatible types (a policy author's typo)
fails the condition rather than crashing the request. Both are deliberate fail-closed choices.

### `app/db/repository.py`, `repositories.py`, `attributes.py` — unchanged, reused further

`Repository` itself didn't change at all for this rewrite — it's now shared by six models instead
of two (`User`, `Document`, `UserAttribute`, `DocumentAttribute`, `Policy`, `PolicyCondition`),
proof that "one generic class, reused" wasn't just true by coincidence with exactly two models.
`attributes.py` is new but thin: `get_attribute`/`set_attribute`/`get_all_attributes` are just
`Repository.get_by`/`.create`/`.list` under names that read naturally at the call site.

### `app/routes/documents.py` — same three endpoints, now calling the engine

`list_documents`, `create_document`, `delete_document` keep the same shape as before — filter,
gate-then-create, gate-then-delete — but each now builds a `resource_attrs` dict (fetched from the
database for read/delete, built from the incoming payload for create, since there's no row yet) and
an `environment` dict, then calls `is_allowed(...)` instead of a specific named function. Responses
are composed explicitly via `_to_document_out`, for the same reason `auth.py` needed
`_to_user_out` — `department`/`sensitivity` aren't columns to read off the ORM object anymore.

### `seed.py` — now seeds rules, not just data

Same three demo users and three demo documents as always, but `department`/`clearance_level`/
`sensitivity` are inserted as attribute rows instead of set as columns. The new part is the
`POLICIES` list at the top of the file — it's the literal data-form of the three original rules,
and it's worth reading side by side with the docstring in `engine.py` to see the mapping concretely.

### `tests/` — three files, one for each layer

`test_repository.py` proves the generic class works identically across three structurally
different models (an identity row, an attribute row). `test_engine.py` tests the interpreter in
total isolation — no HTTP, no seed data, just hand-built `Policy`/`PolicyCondition` rows — covering
AND, OR-across-policies, default-deny, missing attributes, inactive policies, and non-ALLOW
effects. `test_access_control.py` is the same 5 end-to-end scenarios as before this rewrite,
asserting the exact same outcomes — the point of this whole exercise was that *where* the rules
live changed, not *what* they decide.

## 4. Why this isn't as complicated as it might feel

This genuinely is a bigger project than it was — being honest about that rather than pretending
otherwise. But it splits into pieces the same way as before:

**Boilerplate shared with every FastAPI project in this pair**: `database.py`, `schemas.py`,
`security.py`, `main.py` — untouched by any of this.

**The generic machinery, proven to actually generalize**: `db/repository.py` — one class, ~30
lines, now doing real work across six models instead of two.

**The policy engine itself**: `engine.py` is about 60 lines including comments, and it's the whole
mechanism — one function that reads rows and compares them. The complexity moved from "three
hardcoded functions" to "one generic interpreter plus the data it interprets" — it didn't
disappear, it relocated to where it can be changed without a deploy.

## 5. Questions your manager might ask, and how to answer them

**"Why did you rebuild this as a policy engine instead of leaving the three functions as they were?"**
Because the requirement changed: being able to add a new attribute or a new access rule without
shipping code isn't something three hardcoded Python functions can do, no matter how well-written
they are. The functions were the right choice when the attribute set was fixed and known — two
attributes per model, unlikely to change. Once "add attributes and rules on the fly" became a real
requirement, the trade flipped: the flexibility is worth the added indirection.

**"Isn't storing attributes as untyped JSON risky?"**
Yes, and that's a real cost, not a hidden one — a policy author's typo (comparing a string where a
number belongs) now fails at evaluation time instead of being caught by the database schema the way
a typed `Integer` column would catch it. `engine.py` fails closed on bad comparisons rather than
crashing, which limits the damage, but it doesn't eliminate the trade. It's the accepted price of
"change things without deploying."

**"How do you know the rewrite didn't change behavior?"**
`test_access_control.py` is literally the same 5 scenarios, asserting the same outcomes, as the
version of this project before this rewrite — same-department read, cross-department read gated by
clearance, create scoped to department+clearance, delete requiring clearance, delete requiring
business hours. All 5 still pass unchanged. That's the actual evidence, not just an assertion.

**"How would I add a new attribute, like `country`, without touching code?"**
`set_attribute(user_attr_repo, user.id, "country", "IN")` — one `INSERT`. `engine.py` doesn't need
to know `country` exists in advance; `get_all_attributes` reads whatever rows are actually there.

**"How would I add a whole new rule, like the hospital example we discussed?"**
Insert a `Policy` row (`resource_type`, `action`, `effect="ALLOW"`) and its `PolicyCondition` rows
— one row per ANDed line of the rule. `seed.py`'s `POLICIES` list is a working example of exactly
this, for the three simpler rules already in this project.

**"What's the actual cost of this flexibility, beyond the type-safety point?"**
Performance: an access check is now several queries (subject attributes, resource attributes,
matching policies, their conditions) plus in-Python evaluation, versus one column comparison
before. Irrelevant at this project's scale, genuinely worth an indexing/caching strategy at real
scale. Also debuggability: "why was this denied" now means tracing through rows in three tables
instead of reading one function — which is exactly why an authorization decision log (recording
which policy and which condition passed or failed) is a natural next addition, though it isn't
built in this pass.

**"When would you NOT do this — just keep it as hardcoded functions?"**
When the attribute set and rule set are genuinely fixed and known, and nobody except an engineer is
ever going to change them. Reaching for a data-driven policy engine to handle two attributes that
will never change is solving a problem you don't have — the complexity here is only worth it
because the requirement (change without deploying) was real and explicit, not because it's
generically "better."

## 6. If you want to go further

- **An authorization decision log.** Record which `Policy`/`PolicyCondition` passed or failed per
  request — the natural next feature now that every check is already made of named, loggable
  pieces, and something raised earlier in this project as wanted.
- **OR/nested conditions.** Right now conditions within a policy are AND-only, and OR only happens
  across separate policies. A real boolean-tree evaluator would support arbitrary nesting, at real
  added complexity to `engine.py`.
- **A rule-authoring UI.** The whole point of this design is that rules are just database rows —
  the natural next step is a small admin UI so someone who isn't an engineer can actually add them.
