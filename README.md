# ABAC Boilerplate

A minimal, readable FastAPI project demonstrating **Attribute-Based Access Control** — access is
decided per request by evaluating attributes of the user and the resource. There are no roles, and
as of this branch, no hardcoded rule functions either: both the attributes and the rules that
evaluate them live as data in Postgres, so adding either doesn't require a code change or a deploy.

## The model

Compare this to [rbac-boilerplate](../RBAC%20Boilerplate): instead of `user → role → permission`,
every check here reads facts about a `User` and a `Document`, and runs a rule against them.

Identity tables (`users`, `documents`) hold only what's mechanically necessary to exist — auth
fields for a user, title/body/owner for a document. Nothing policy-relevant lives there.

Attribute tables (`user_attributes`, `document_attributes`) hold the actual policy-relevant facts,
one row per fact: `department`, `clearance_level`, `sensitivity`, or anything else you add.
Attribute rows are `(entity_id, name, value)` — adding a brand-new kind of attribute, for any user
or document, is an `INSERT`, not a migration.

Rule tables (`policies`, `policy_conditions`) hold the access rules themselves as data. A `policies`
row is a header — "ALLOW `<action>` on `<resource_type>` if..." — and each `policy_conditions` row
is one ANDed line of that rule, comparing an attribute against another attribute or a literal value.
Multiple policy rows for the same action are OR'd together. See `app/engine.py` for the evaluator,
and `seed.py` for exactly what the three rules below look like as rows.

The three rules currently seeded:

- **Read** — same department, OR cleared high enough (`clearance_level >= sensitivity`) to see across departments.
- **Create** — can only create a document in your own department, and can't set its sensitivity above your own clearance.
- **Delete** — clearance high enough, *and* only during business hours (9am–6pm) — the strictest check, mixing subject, resource, and an environment attribute.

## Project structure

```
app/
  main.py           # FastAPI app + router registration
  database.py       # SQLAlchemy engine/session (SQLite by default, Postgres via DATABASE_URL)
  models.py         # User, Document (identity) + *Attribute + Policy/PolicyCondition (rules as data)
  schemas.py        # Pydantic request/response models -- API shape is unchanged by any of this
  security.py       # password hashing, JWT encode/decode
  auth.py            # /auth/register, /auth/login, /auth/me, get_current_user
  environment.py      # business-hours constants + get_current_time -- the one thing that stays code
  engine.py            # is_allowed() -- evaluates Policy/PolicyCondition rows generically
  db/
    repository.py      # generic Repository[ModelType] -- get/get_by/list/create/delete, written once
    repositories.py     # Depends() factories -- now six models share this one class, unmodified
    attributes.py        # get_attribute / set_attribute / get_all_attributes, built on Repository
  routes/
    documents.py       # list (filtered), create, delete -- each calls engine.is_allowed
seed.py                # demo users/documents/attributes, AND the 3 rules above, all as data
tests/
  test_access_control.py  # same 5 scenarios as before this rewrite, same outcomes
  test_repository.py      # generic Repository proven across 3 structurally different models
  test_engine.py           # the interpreter itself: AND, OR, default-deny, each attribute source
docker-compose.yml       # local PostgreSQL for development
```

## Data access: one generic repository, not one per model

Nothing here calls `db.query(...)` directly. Everything goes through `Repository[ModelType]`
(`app/db/repository.py`) — a single generic class holding the five operations every model needs:
`get`, `get_by`, `list`, `create`, `delete`. It's now shared by **six** different models —
`User`, `Document`, `UserAttribute`, `DocumentAttribute`, `Policy`, `PolicyCondition` — and none of
them required a single change to `repository.py` to work. `attributes.py`'s helpers are built
entirely on top of it too: `get_attribute`/`set_attribute` are just `Repository.get_by`/`.create`
under a friendlier name.

It also follows **RORO** (Receive an Object, Return an Object): every method takes a single dict
in — fields to set, or filters to match — and returns a single object out.

## Rules as data: adding an attribute or a rule without deploying

This is the part that changed from earlier in the project. Two concrete examples:

**Adding a new kind of attribute** — say, `country` — to every user: no model change, no
migration. Just insert rows: `set_attribute(user_attr_repo, user.id, "country", "IN")`. The engine
already knows how to read it, because `get_all_attributes` reads whatever rows exist, not a fixed
set of columns.

**Adding a whole new rule** without touching Python: insert a `Policy` row plus its
`PolicyCondition` rows. For example, a rule like "engineering can read finance docs on Fridays"
would be one new `Policy` (`resource_type="document", action="read"`) with conditions comparing
`subject.department`, a literal, and an `environment` key your request-time code already knows how
to supply. `app/engine.py` doesn't change; only the data does.

The cost of this flexibility, worth stating plainly: attribute values flow through as untyped JSON,
so a policy author's typo (comparing a string where a number belongs) fails at evaluation time
instead of being caught by the database schema the way a typed `Integer` column would catch it.
`app/engine.py` fails closed on that (a bad comparison denies rather than raising a 500), but it's
a real trade against the type safety a fixed-column design would have given you.

## Running it

Uses [uv](https://docs.astral.sh/uv/) for dependency management — same convention as `rbac-boilerplate` and `FAST-API Boilerplate`.

```
uv sync --group dev
uv run python seed.py
uv run uvicorn app.main:app --reload
```

Open [http://localhost:8000/docs](http://localhost:8000/docs) for interactive API docs.

## Using PostgreSQL instead of SQLite

The default `sqlite:///./abac.db` needs no setup, which is why it's the default. To run against
PostgreSQL instead, nothing in the code changes, only `DATABASE_URL`:

```
docker compose up -d
export DATABASE_URL=postgresql+psycopg://abac:abac@localhost:5432/abac
uv sync --group dev
uv run python seed.py
uv run uvicorn app.main:app --reload
```

See `.env.example`. The credentials in `docker-compose.yml` are dev-only defaults for a container
that only talks to `localhost` — not meant for anything beyond local development.

### Changing access instantly, without re-registering

Nothing caches attributes, and nothing embeds them in the JWT — `engine.is_allowed` reads every
attribute fresh, off the database, on every single request. That means you can update a user's
access directly, with no redeploy and no code change at all — not even for a brand-new kind of
attribute:

```sql
UPDATE user_attributes SET value = '3' WHERE entity_id = 2 AND name = 'clearance_level';
```

Bob's *next* API call reflects the change immediately — no re-registration, no re-login, no
restart. This was already true before this rewrite (attributes were already read live); what's new
is that it now also applies to attributes and rules that don't exist yet at the time you write this
sentence.

## Running the tests

```
uv run pytest
```

21 tests: 5 access-control scenarios end-to-end through the API (unchanged outcomes from before
this rewrite), 7 proving the generic repository works identically across structurally different
models, and 9 exercising the policy engine directly — AND-within-a-policy, OR-across-policies,
default-deny, and each of the subject/resource/environment/literal attribute sources.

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

RBAC's `GET /documents` either worked for a role or returned 403 outright — the whole endpoint was gated once. ABAC's version can't work that way, because "can this user read" depends on *which* document is being asked about, not just who's asking. So `list_documents` fetches every row and checks each one through `engine.is_allowed` individually. This is a real architectural difference, not just a style choice: it's the natural consequence of authorization depending on resource attributes instead of a fixed grant.

## Notes

- SQLite via SQLAlchemy so it runs with zero setup; swap `DATABASE_URL` for a Postgres DSN and nothing else changes.
- JWT auth is intentionally minimal (no refresh tokens/revocation) — this project's focus is authorization, not authentication.
- `environment.py`'s `get_current_time()` stands in for a real environment attribute source. In a production system this might read a request header, a timezone-aware business calendar, or a geolocation service instead of the server's local clock.
- There's no authorization decision log (recording which policy/condition passed or failed per request) yet — a natural next addition given everything is already named data, but not built in this pass.
