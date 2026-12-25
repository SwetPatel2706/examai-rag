from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
import uuid
import httpx

from app.db.session import get_db
from app.models.user import User
from app.auth.supabase_client import (
    SupabaseRateLimitError,
    SupabaseUpstreamError,
    supabase_auth,
)

security = HTTPBearer()

async def get_authenticated_user_id(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> uuid.UUID:
    """Verify the bearer token with Supabase Auth and return its user id."""
    try:
        supabase_user = await supabase_auth.verify_token(credentials.credentials)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e),
            headers={"WWW-Authenticate": "Bearer"},
        ) from e
    except (httpx.HTTPError, SupabaseRateLimitError, SupabaseUpstreamError) as e:
        # Not a verdict on the token: 503 keeps the client's session intact.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service unavailable",
        ) from e

    user_id_str = supabase_user.get("id")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User ID not found in auth payload",
        )
    try:
        return uuid.UUID(user_id_str)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid User ID format",
        ) from e


def get_current_user(
    user_id: uuid.UUID = Depends(get_authenticated_user_id),
    db: Session = Depends(get_db),
) -> User:
    """Load the verified user's database profile.

    Deliberately a sync dependency: FastAPI runs it in the threadpool, so the
    query never blocks the event loop.
    """
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User database profile not found",
        )
    return user


class RoleChecker:
    def __init__(self, allowed_roles: list[str]):
        self.allowed_roles = allowed_roles

    def __call__(self, current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in self.allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access forbidden. Required role: one of {self.allowed_roles}",
            )
        return current_user

# Common dependencies
require_teacher = RoleChecker(["teacher"])
require_student = RoleChecker(["student"])
require_admin = RoleChecker(["admin"])
