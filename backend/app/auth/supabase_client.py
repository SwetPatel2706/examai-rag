import logging
from typing import Dict, Any, Optional
import httpx
from app.config import settings

logger = logging.getLogger(__name__)


class SupabaseUserLookupIncompleteError(Exception):
    """Raised when admin user lookup cannot complete full pagination scan."""
    pass


class SupabaseRateLimitError(Exception):
    """Raised when Supabase rejects a request because of rate limiting."""


class SupabaseUpstreamError(Exception):
    """Raised when Supabase returns an unexpected provider response."""


class SupabaseAuthClient:
    def __init__(self):
        # Ensure we construct valid urls with /auth/v1
        base_url = settings.SUPABASE_URL
        if not base_url.startswith("http://") and not base_url.startswith("https://"):
            base_url = f"https://{base_url}.supabase.co"
        self.auth_url = f"{base_url}/auth/v1"
        self.anon_key = settings.SUPABASE_ANON_KEY
        self.service_key = settings.SUPABASE_SERVICE_ROLE_KEY
        self.client = httpx.AsyncClient()

    async def login(self, email: str, password: str) -> Dict[str, Any]:
        """Authenticate user with email and password."""
        url = f"{self.auth_url}/token?grant_type=password"
        headers = {
            "apikey": self.anon_key,
            "Content-Type": "application/json"
        }
        data = {
            "email": email,
            "password": password
        }
        try:
            response = await self.client.post(url, headers=headers, json=data)
        except httpx.HTTPError:
            raise
        if response.status_code != 200:
            if response.status_code == 429:
                raise SupabaseRateLimitError("Authentication provider rate limit exceeded")
            if response.status_code >= 500:
                raise SupabaseUpstreamError(
                    f"Authentication provider returned HTTP {response.status_code}"
                )
            try:
                error_detail = response.json().get("error_description", "Invalid login credentials")
            except Exception:
                error_detail = "Invalid login credentials"
            raise ValueError(error_detail)
        return response.json()

    async def verify_token(self, token: str) -> Dict[str, Any]:
        """Verify token and get user info."""
        url = f"{self.auth_url}/user"
        headers = {
            "apikey": self.anon_key,
            "Authorization": f"Bearer {token}"
        }
        response = await self.client.get(url, headers=headers)
        if response.status_code == 429:
            raise SupabaseRateLimitError("Authentication provider rate limit exceeded")
        if response.status_code >= 500:
            # A provider outage says nothing about the token: reporting it as
            # "expired" would log every active user out.
            raise SupabaseUpstreamError(
                f"Authentication provider returned HTTP {response.status_code}"
            )
        if response.status_code != 200:
            raise ValueError("Invalid or expired session token")
        return response.json()

    async def admin_create_user(self, email: str, password: str) -> Dict[str, Any]:
        """Create a user with the service role key (seeding + admin panel).

        If the email already has an auth account, that account is returned with
        ``already_existed`` set so callers never treat it as one they created
        (e.g. by deleting it during cleanup).
        """
        url = f"{self.auth_url}/admin/users"
        headers = {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
            "Content-Type": "application/json"
        }
        data = {
            "email": email,
            "password": password,
            "email_confirm": True
        }
        response = await self.client.post(url, headers=headers, json=data)
        if response.status_code not in (200, 201):
            # Check if user already exists
            try:
                error_info = response.json()
            except Exception:
                error_info = {}
            if not isinstance(error_info, dict):
                error_info = {}
            msg = error_info.get("msg") or error_info.get("error", "Failed to create user")
            if self._is_duplicate_email_error(error_info, msg):
                # Attempt to look up the user by email
                user = await self._admin_get_user_by_email(email)
                if user:
                    return {**user, "already_existed": True}
            raise ValueError(msg)
        return response.json()

    @staticmethod
    def _is_duplicate_email_error(error_info: Dict[str, Any], msg: Any) -> bool:
        """GoTrue reports duplicates through ``error_code`` on current versions
        and only through the message wording on older ones."""
        if error_info.get("error_code") in ("email_exists", "user_already_exists"):
            return True
        text = msg.lower() if isinstance(msg, str) else ""
        return "already" in text and ("registered" in text or "exists" in text)

    async def admin_set_password(self, user_id: str, password: str) -> None:
        """Set a user's password with the service role key."""
        url = f"{self.auth_url}/admin/users/{user_id}"
        headers = {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
            "Content-Type": "application/json",
        }
        response = await self.client.put(
            url, headers=headers, json={"password": password, "email_confirm": True}
        )
        if response.status_code != 200:
            raise SupabaseUpstreamError(
                f"Authentication provider returned HTTP {response.status_code}"
            )

    async def admin_delete_user(self, user_id: str) -> None:
        """Delete a user with the service role key (for admin user removal)."""
        url = f"{self.auth_url}/admin/users/{user_id}"
        headers = {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
        }
        response = await self.client.delete(url, headers=headers)
        if response.status_code not in (200, 204, 404):
            try:
                error_info = response.json()
            except Exception:
                error_info = {}
            msg = error_info.get("msg") or error_info.get("error", "Failed to delete user")
            raise ValueError(msg)

    async def _admin_get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        """List users with pagination to find one by email (admin helper)."""
        headers = {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}"
        }
        page = 1
        per_page = 50
        max_pages = 100
        while page <= max_pages:
            url = f"{self.auth_url}/admin/users?page={page}&per_page={per_page}"
            response = await self.client.get(url, headers=headers)
            if response.status_code != 200:
                logger.warning(
                    "Supabase admin user lookup failed: HTTP %s",
                    response.status_code,
                )
                raise SupabaseUserLookupIncompleteError(
                    f"Lookup incomplete due to HTTP {response.status_code}"
                )
            try:
                users_list = response.json()
            except Exception as exc:
                logger.warning(
                    "Supabase admin user lookup returned a non-JSON body: %s",
                    type(exc).__name__,
                )
                raise SupabaseUserLookupIncompleteError(
                    f"Lookup incomplete due to invalid JSON: {type(exc).__name__}"
                )

            batch = []
            if isinstance(users_list, list):
                batch = users_list
            elif isinstance(users_list, dict) and "users" in users_list:
                batch = users_list["users"]

            if not batch:
                return None

            for u in batch:
                if not isinstance(u, dict):
                    continue
                if u.get("email") == email:
                    return u

            if len(batch) < per_page:
                return None

            if page == max_pages:
                raise SupabaseUserLookupIncompleteError(
                    f"Lookup incomplete: reached max_pages limit ({max_pages})"
                )

            page += 1

        return None


    async def refresh(self, refresh_token: str) -> Dict[str, Any]:
        """Exchange a refresh token for a new session.

        Supabase rotates the refresh token on every call, so the caller must
        persist the returned ``refresh_token`` (here: a fresh HttpOnly cookie).
        """
        url = f"{self.auth_url}/token?grant_type=refresh_token"
        headers = {
            "apikey": self.anon_key,
            "Content-Type": "application/json",
        }
        data = {"refresh_token": refresh_token}
        try:
            response = await self.client.post(url, headers=headers, json=data)
        except httpx.HTTPError:
            raise
        if response.status_code != 200:
            if response.status_code in (400, 401, 403):
                try:
                    error_detail = response.json().get("error_description", "Invalid or expired refresh token")
                except Exception:
                    error_detail = "Invalid or expired refresh token"
                raise ValueError(error_detail)
            if response.status_code == 429:
                raise SupabaseRateLimitError("Authentication provider rate limit exceeded")
            raise SupabaseUpstreamError(
                f"Authentication provider returned HTTP {response.status_code}"
            )
        try:
            payload = response.json()
        except Exception as exc:
            raise SupabaseUpstreamError(
                f"Authentication provider returned a non-JSON response: {type(exc).__name__}"
            ) from exc
        if not isinstance(payload, dict):
            raise SupabaseUpstreamError(
                "Authentication provider returned an unexpected response shape"
            )
        access_token = payload.get("access_token")
        new_refresh_token = payload.get("refresh_token")
        if not isinstance(access_token, str) or not access_token:
            raise SupabaseUpstreamError(
                "Authentication provider response is missing a valid access_token"
            )
        if not isinstance(new_refresh_token, str) or not new_refresh_token:
            raise SupabaseUpstreamError(
                "Authentication provider response is missing a valid refresh_token"
            )
        return payload

    async def logout(self, token: str) -> None:
        url = f"{self.auth_url}/logout"
        headers = {
            "apikey": self.anon_key,
            "Authorization": f"Bearer {token}"
        }
        response = await self.client.post(url, headers=headers)
        # 401/403/404 mean the session is already gone, which is the goal.
        if response.status_code >= 500 or response.status_code == 429:
            raise SupabaseUpstreamError(
                f"Authentication provider returned HTTP {response.status_code}"
            )

    async def aclose(self) -> None:
        """Release the connection pool (called on application shutdown)."""
        await self.client.aclose()
        # A fresh client opens no sockets until used, and keeps the module
        # singleton usable if the app is started again in the same process.
        self.client = httpx.AsyncClient()


supabase_auth = SupabaseAuthClient()
