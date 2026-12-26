import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.db.session import get_db
from app.auth.dependencies import get_current_user
from app.auth.rate_limits import check_login_allowed, record_login_failure
from app.auth.supabase_client import (
    SupabaseRateLimitError,
    SupabaseUpstreamError,
    supabase_auth,
)
from app.models.user import User
from app.schemas.auth import LoginRequest, LoginResponse, UserProfileResponse
from app.schemas.common import StandardResponse
import httpx

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

# Logout must work with an expired (or absent) access token, so it cannot use
# the strict bearer dependency.
_optional_bearer = HTTPBearer(auto_error=False)

# The refresh token is an HttpOnly cookie (JS can never read it), scoped to
# /api/auth so it is only sent to login/refresh/logout. Secure/SameSite come
# from settings (see Settings.refresh_cookie_samesite).
REFRESH_COOKIE_NAME = "examai_refresh"
REFRESH_COOKIE_PATH = "/api/auth"
REFRESH_COOKIE_MAX_AGE = 60 * 60 * 24 * 30  # 30 days, Supabase session lifetime


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=REFRESH_COOKIE_MAX_AGE,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite=settings.refresh_cookie_samesite,
        path=REFRESH_COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response) -> None:
    # Attributes must match the ones used to set it: browsers ignore a
    # cross-site Set-Cookie that is not SameSite=None; Secure.
    response.delete_cookie(
        REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite=settings.refresh_cookie_samesite,
    )


@router.post("/login", response_model=StandardResponse)
async def login(request: Request, request_body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    """Log in a seeded user using email and password.

    The refresh token is delivered as an HttpOnly cookie and never returned
    to JavaScript as the primary storage channel; the access token stays in
    the JSON body for the Bearer header.
    """
    check_login_allowed(request, request_body.email)
    try:
        auth_data = await supabase_auth.login(request_body.email, request_body.password)
    except ValueError as e:
        record_login_failure(request, request_body.email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e)
        )
    except SupabaseRateLimitError as e:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(e)) from e
    except SupabaseUpstreamError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e)) from e
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service unavailable. Please check your Supabase project status or network connection.",
        ) from e

    # Fetch corresponding database profile
    try:
        user_uuid = uuid.UUID(auth_data["user"]["id"])
    except (KeyError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user id in auth data"
        )

    db_user = await run_in_threadpool(db.get, User, user_uuid)
    if not db_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User database profile not found"
        )

    _set_refresh_cookie(response, auth_data["refresh_token"])

    response_data = LoginResponse(
        access_token=auth_data["access_token"],
        token_type=auth_data.get("token_type", "bearer"),
        expires_in=auth_data["expires_in"],
        user=UserProfileResponse.model_validate(db_user)
    )
    return StandardResponse.ok(data=response_data.model_dump())


@router.post("/refresh", response_model=StandardResponse)
async def refresh(request: Request, response: Response):
    """Silent re-auth: exchange the HttpOnly refresh cookie for a fresh access
    token. Supabase rotates the refresh token on every call, so the cookie is
    re-issued here. No Authorization header required — the cookie is the
    credential."""
    token = request.cookies.get(REFRESH_COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token"
        )
    try:
        auth_data = await supabase_auth.refresh(token)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e)
        )
    except SupabaseRateLimitError as e:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(e)) from e
    except SupabaseUpstreamError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e)) from e
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service unavailable",
        ) from e
    new_refresh_token = auth_data.get("refresh_token")
    if new_refresh_token:
        _set_refresh_cookie(response, new_refresh_token)
    return StandardResponse.ok(data={
        "access_token": auth_data["access_token"],
        "token_type": auth_data.get("token_type", "bearer"),
        "expires_in": auth_data.get("expires_in", 3600),
    })


@router.post("/logout", response_model=StandardResponse)
async def logout(
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(_optional_bearer),
):
    """Always clears the refresh cookie, then revokes the remote session on a
    best-effort basis.

    Failing here would leave the cookie in place, and the next page load would
    silently sign the user back in.
    """
    _clear_refresh_cookie(response)
    if credentials is not None:
        try:
            await supabase_auth.logout(credentials.credentials)
        except Exception as e:
            logger.warning("Remote session revocation failed: %s %s", type(e).__name__, e)
    return StandardResponse.ok(data={"message": "Logged out successfully"})


@router.get("/me", response_model=StandardResponse)
def get_me(current_user: User = Depends(get_current_user)):
    """Get the current authenticated user's database profile."""
    profile = UserProfileResponse.model_validate(current_user)
    return StandardResponse.ok(data=profile.model_dump())
