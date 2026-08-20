# ABAC Boilerplate — Code Walkthrough & Manager Q&A

This is your study copy. Read section 1 first even if you're tempted to skip to the code.

## 1. The idea, in one paragraph

RBAC answers "what can this user do" by asking which roles they hold. ABAC answers the same question a different way: it looks at *attributes* — plain facts about the user (their department, their clearance level) and plain facts about the thing they're trying to touch (its department, its sensitivity) — and runs a rule against them, fresh, on every single request. There's no role to look up and no pre-assigned bundle of permissions; the decision is computed each time from whatever attributes happen to be true right now. That's the whole mechanism. Everything else in this project is the same plumbing as the RBAC one (auth, database, routing) wrapped around three rule functions.

## 2. How to run it

```bash
cd abac-boilerplate
uv sync --group dev
uv run python seed.py
uv run uvicorn app.main:app --reload
```

Open **http://localhost:8000/docs**. Log in as `bob@example.com` / `password123` (`POST /auth/login`, JSON body), authorize with the token, and call `GET /documents` — you'll see two documents. Now log out and log in as `alice@example.com` / `password123` instead, call the same endpoint — you'll see three. Same endpoint, same code path, different results, because the two users have different attributes. That difference *is* ABAC; everything else exists to make that moment possible.

To run the automated tests:

```bash
uv run pytest
```

## 3. File-by-file walkthrough

Same order as the RBAC walkthrough — the order data flows through the app, not alphabetical.

### `app/database.py` — identical in shape to the RBAC project

One SQLAlchemy `engine`, a `SessionLocal` factory, and a `get_db()` generator FastAPI calls per request. Nothing ABAC-specific here — every project in this pair sets up storage the same way.

### `app/models.py` — the shape of the data, and what's *not* here

Two tables: `User` and `Document`. Compare the field list to the RBAC project's `models.py`: there's no `Role`, no `Permission`, no join tables. Instead, `User` carries `department` and `clearance_level` directly as columns, and `Document` carries `department` and `sensitivity` directly. That absence is the point — in ABAC, attributes are just data sitting on the record itself, not a separate layer of indirection you look up.

### `app/schemas.py` — same job as in RBAC

Pydantic models for what goes in and out of the API, kept separate from the database models so the JWT/password fields never leak into a response and a column rename doesn't silently change the public API. `UserCreate` and `DocumentCreate` now carry the attribute fields (`department`, `clearance_level` / `sensitivity`) since those have to come from somewhere when a user or document is created.

### `app/security.py` and `app/auth.py` — copy-identical pattern to RBAC

Password hashing (bcrypt via passlib), JWT issuing/decoding, and a plain JSON + `HTTPBearer` login (not OAuth2's form-encoded flow) — same reasoning as the RBAC project: `HTTPBearer` reads a token out of the `Authorization` header and nothing else, without dragging in OAuth2 concepts (scopes, grant types) this project has no use for. `get_current_user` answers "who is calling"; it's identical to RBAC's version because authentication doesn't change between the two projects — only authorization does.

### `app/policies.py` — the enforcement point (the file that matters most)

This is RBAC's `rbac.py`, rewritten around attributes instead of roles. Three plain functions:

```python
def can_read(user: User, document: Document) -> bool:
    return user.department == document.department or user.clearance_level >= document.sensitivity
```

Read that literally: same department, or cleared high enough — no lookup table involved, just two attribute comparisons. `can_create` and `can_delete` follow the same shape, just with different attributes in play (see the README's rule table). Nothing here is hidden behind a class hierarchy or a rules engine — a policy in this project is just a function that returns `True` or `False`.

The one new idea here that RBAC's dependencies didn't need: `get_current_time()`. RBAC never had to reason about "when" — a role either grants a permission or it doesn't, full stop. ABAC's `can_delete` needs an *environment* attribute (is it currently business hours), and that has to come from somewhere. `get_current_time()` is a dependency function exactly like `get_db()` — normally it returns the real clock, but tests override it to a fixed value so the business-hours check doesn't depend on when you happen to run the test suite. Same override mechanism, same reason for existing.

### `app/routes/documents.py` — three endpoints, three different shapes of check

This is where the RBAC and ABAC projects diverge the most, and it's worth reading closely:

- **`GET /documents`** doesn't gate the whole endpoint — it fetches every document and filters the list through `can_read` per row: `[doc for doc in db.query(Document).all() if can_read(user, doc)]`. RBAC's list endpoint either worked for your role or 403'd outright; that's not possible here, because whether you can read *depends on which document you're asking about*. Row-level filtering is the natural consequence of attributes living on the resource instead of a fixed role grant — not a stylistic choice.
- **`POST /documents`** checks attributes against the *document being proposed*, before it's saved: `can_create(user, payload.department, payload.sensitivity)`. There's no existing row to load yet, so the check runs against the incoming request body directly.
- **`DELETE /documents/{id}`** loads the real document, then runs `can_delete(user, doc, now)` — the only rule that pulls in all three attribute categories at once: subject (`clearance_level`), resource (`sensitivity`), and environment (`now`).

### `app/main.py` — wiring, same shape as RBAC

Creates the app, calls `Base.metadata.create_all` on startup, registers the `auth` and `documents` routers. No `admin` router here — there's no role-assignment concept in ABAC; a real version of this project would instead need an endpoint to update a user's own attributes, which is out of scope for this demo.

### `seed.py` — three users, three documents, chosen deliberately

Not random data: alice/bob are in the same department but different clearance levels, and carol is in a different department entirely, specifically so the interesting cross-department cases actually show up when you try the API by hand (see the README's "Trying it out" section for exactly which calls to make).

### `tests/test_access_control.py` — proof the rules actually hold

Five tests, each one a direct translation of a line from the README's rule table into an assertion: same-department read always works regardless of sensitivity; cross-department read depends on clearance; create is scoped to your own department and capped by your own clearance; delete needs both clearance *and* business hours, checked independently (a `frozen_time` fixture flips the clock between "10am" and "10pm" without touching real time).

## 4. Why this isn't as complicated as it might feel

Ignoring `__init__.py` files, this is 9 files and a similar line count to the RBAC project. Split the same way as before:

**Boilerplate shared with every FastAPI project in this pair** (not ABAC-specific): `database.py`, `schemas.py`, `security.py`, `auth.py`, `main.py` — these are near-identical to the RBAC project on purpose.

**The actual ABAC logic**: three functions in `policies.py`, totaling about 15 lines, plus the one-line filter expression in `list_documents`. That's genuinely the whole mechanism. If you want the one-sentence version for a manager conversation: *"every check reads a couple of attributes off the user and the resource and compares them — there's no roles table anywhere in this project."*

## 5. Questions your manager might ask, and how to answer them

**"How is this different from the RBAC project you built?"**
RBAC pre-assigns permissions to roles and roles to users, so a check is really "does any role this user holds include permission X." ABAC has no roles at all — every check reads live attributes off the user and the resource (department, clearance, sensitivity, sometimes time) and evaluates a rule against them on the spot. RBAC answers "who is this person," ABAC answers "what's true about this specific request right now."

**"Why does the document list look different depending on who's logged in?"**
Because `GET /documents` filters per row instead of gating the whole endpoint. Each document has its own department and sensitivity, so "can I read this" is a question that has to be asked once per document, not once per request. That's `list_documents` in `routes/documents.py` — a plain filter over `can_read`.

**"What's the environment attribute doing there, and why does it need special test handling?"**
`can_delete` checks business hours as well as clearance, to show that ABAC rules can factor in things beyond who-you-are and what-you're-touching. The clock is read through a `get_current_time()` dependency instead of calling `datetime.now()` directly inside the rule, so tests can freeze it to a known value — otherwise a test asserting "deletes are blocked at 10pm" would only pass if you happened to run the suite at 10pm.

**"How do you know the rules actually hold?"**
`tests/test_access_control.py` — 5 tests, each asserting one specific boundary from the rules: same-department read, cross-department read gated by clearance, create scoped to department+clearance, delete requiring clearance, delete requiring business hours. They run against an isolated in-memory database.

**"When would you reach for ABAC over RBAC in a real system?"**
RBAC is simpler to reason about and administer when access genuinely maps onto a small number of job functions ("admin," "editor," "viewer") — you manage access by moving people between roles. ABAC is worth the extra complexity when access depends on data that doesn't fit neatly into a role — multi-tenant systems (a user's org/department), fine-grained sensitivity levels, time- or location-based restrictions, or anything where the *combination* of attributes matters more than a fixed job title. Plenty of real systems use both: coarse RBAC roles for broad capability, ABAC-style attribute checks layered on top for the fine-grained cases.

**"What would you change before this went to production?"**
Same three answers as the RBAC project, in the same order of importance: no refresh-token/revocation story for JWTs yet; `SECRET_KEY` needs to come from a real secrets manager instead of an env-var default; SQLite would move to Postgres for concurrent writes (a one-line `DATABASE_URL` change). Specific to this project: `get_current_time()` reads the server's local clock, which is a reasonable stand-in for a demo but a real system would want a timezone-aware business calendar rather than raw server time.

## 6. If you want to simplify further

- **Drop the business-hours rule** and keep `can_delete` to just clearance — removes the `get_current_time` dependency and the environment-attribute teaching point, but simplifies `policies.py` and the tests that depend on frozen time.
- **Drop the create-time attribute check** and just require login for `POST /documents` — loses the "department + clearance ceiling" lesson but removes one of the three rules if two feels like enough to make the point.

Say the word if you want either cut before showing this to anyone.
