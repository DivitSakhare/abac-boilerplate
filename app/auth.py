"""Authentication: register, login, and 'who is calling' resolution.

This file answers "who is the user" -- see engine.py for "what are they
allowed to do". Keeping those questions apart is deliberate: authentication
and authorization are different concerns, and it matters more now than ever
-- `User` no longer carries department/clearance_level as columns at all,
so this file has to explicitly fetch and attach attributes when building a
response, rather than relying on FastAPI reading them straight off the ORM
object.

Login is plain JSON + HTTP Bearer (not OAuth2's form-encoded username/password
flow) -- same convention as the FAST-API Boilerplate and rbac-boilerplate
projects.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.db.attributes import get_all_attributes, set_attribute
from app.db.repositories import get_user_attribute_repository, get_user_repository
from app.db.repository import Repository
from app.models import User, UserAttribute
from app.schemas import Token, UserCreate, UserLogin, UserOut
from app.security import create_access_token, decode_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])
bearer_scheme = HTTPBearer()


def _to_user_out(user: User, attrs: dict) -> UserOut:
    """Compose the response explicitly instead of returning the ORM object
    directly -- `department`/`clearance_level` aren't columns on User
    anymore, they're rows fetched separately, so FastAPI's from_attributes
    auto-serialization has nothing to read them from.
    """
    return UserOut(
        id=user.id,
        email=user.email,
        department=attrs.get("department"),
        clearance_level=attrs.get("clearance_level"),
    )


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(
    payload: UserCreate,
    user_repo: Repository[User] = Depends(get_user_repository),
    user_attr_repo: Repository[UserAttribute] = Depends(get_user_attribute_repository),
):
    if user_repo.get_by({"email": payload.email}):
        raise HTTPException(status_code=400, detail="Email already registered")
    user = user_repo.create(
        {
            "email": payload.email,
            "hashed_password": hash_password(payload.password),
        }
    )
    set_attribute(user_attr_repo, user.id, "department", payload.department)
    set_attribute(user_attr_repo, user.id, "clearance_level", payload.clearance_level)
    return _to_user_out(user, {"department": payload.department, "clearance_level": payload.clearance_level})


@router.post("/login", response_model=Token)
def login(
    credentials: UserLogin,
    user_repo: Repository[User] = Depends(get_user_repository),
):
    user = user_repo.get_by({"email": credentials.email})
    if not user or not verify_password(credentials.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )
    return Token(access_token=create_access_token(subject=user.email))


def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    user_repo: Repository[User] = Depends(get_user_repository),
) -> User:
    email = decode_token(creds.credentials)
    if email is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = user_repo.get_by({"email": email})
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user


@router.get("/me", response_model=UserOut)
def me(
    user: User = Depends(get_current_user),
    user_attr_repo: Repository[UserAttribute] = Depends(get_user_attribute_repository),
):
    attrs = get_all_attributes(user_attr_repo, user.id)
    return _to_user_out(user, attrs)
