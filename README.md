# ABAC Boilerplate

A minimal, readable FastAPI project demonstrating **Attribute-Based Access Control**: access is decided per request by evaluating attributes of the user and the resource — there are no roles at all.

## The model

Compare this to [rbac-boilerplate](../RBAC%20Boilerplate): instead of `user → role → permission`, every check here just reads plain columns off a `User` and a `Document` and runs a rule function.

- **User** attributes: `department`, `clearance_level` (1–3).
- **Document** attributes: `department`, `sensitivity` (1–3).

Three rules (`app/policies.py`), one per endpoint:

- **Read** — same department, OR cleared high enough (`clearance_level >= sensitivity`) to see across departments.
- **Create** — can only create a document in your own department, and can't set its sensitivity above your own clearance.
- **Delete** — clearance high enough, *and* only during business hours (9am–6pm) — the strictest check, mixing subject, resource, and an environment attribute.

## Project structure

```
app/
  main.py           # FastAPI app + router registration
  database.py       # SQLAlchemy engine/session (SQLite by default)
  models.py         # User, Document -- attributes live as plain columns, no Role/Permission tables
  schemas.py        # Pydantic request/response models
  security.py       # password hashing, JWT encode/decode
  auth.py            # /auth/register, /auth/login, /auth/me, get_current_user
  policies.py         # can_read() / can_create() / can_delete() -- the enforcement point
  routes/
    documents.py       # list (filtered), create, delete -- each backed by a different rule
seed.py                # creates 3 demo users and 3 demo documents
tests/
  test_access_control.py  # pytest suite covering every rule above
```

## Running it

Uses [uv](https://docs.astral.sh/uv/) for dependency management — same convention as `rbac-boilerplate` and `FAST-API Boilerplate`.

```
uv sync --group dev
uv run python seed.py
uv run uvicorn app.main:app --reload
```

Open [http://localhost:8000/docs](http://localhost:8000/docs) for interactive API docs.

## Running the tests

```
uv run pytest
```

Runs against an isolated in-memory database, and overrides the `get_current_time` dependency to freeze the "environment" attribute so the business-hours rule is deterministic instead of depending on when the tests happen to run.

## Demo accounts (from seed.py)

| Email | Password | Department | Clearance |
|---|---|---|---|
| `alice@example.com` | `password123` | engineering | 3 (high) |
| `bob@example.com` | `password123` | engineering | 1 (low) |
| `carol@example.com` | `password123` | finance | 2 (medium) |

## Demo documents (from seed.py)

| Title | Department | Sensitivity |
|---|---|---|
| Engineering Onboarding | engineering | 1 |
| Engineering Architecture | engineering | 3 |
| Finance Report | finance | 2 |

## Trying it out

1. `POST /auth/login` with a JSON body `{"email": ..., "password": ...}` to get a JWT.
2. Send it as `Authorization: Bearer <token>` on:
   - `GET /documents` — log in as **bob** (engineering, low clearance): you'll see both engineering documents, but not the Finance Report. Log in as **alice** (engineering, high clearance) instead: you'll see all three, including the Finance Report — clearance unlocks cross-department reads.
   - `POST /documents` — as bob, creating a document in `engineering` with `sensitivity: 1` succeeds; the same request with `department: finance` or `sensitivity: 3` gets a 403.
   - `DELETE /documents/{id}` — as alice, deleting a document you're cleared for succeeds during business hours and fails outside them (server local time).

## Why row-level filtering instead of an endpoint-level gate

RBAC's `GET /documents` either worked for a role or returned 403 outright — the whole endpoint was gated once. ABAC's version can't work that way, because "can this user read" depends on *which* document is being asked about, not just who's asking. So `list_documents` fetches every row and filters it through `can_read` per document instead. This is a real architectural difference, not just a style choice: it's the natural consequence of authorization depending on resource attributes instead of a fixed grant.

## Notes

- SQLite via SQLAlchemy so it runs with zero setup; swap `DATABASE_URL` for a Postgres DSN and nothing else changes.
- JWT auth is intentionally minimal (no refresh tokens/revocation) — this project's focus is authorization, not authentication.
- `get_current_time()` stands in for a real environment attribute source. In a production system this might read a request header, a timezone-aware business calendar, or a geolocation service instead of the server's local clock.
