import re
import unicodedata
from pathlib import PurePosixPath
from urllib.parse import quote

import httpx
from app.config import settings

# Module-level shared client.  FastAPI shutdown hook (registered in main.py)
# calls close_shared_client() so the connection pool is released cleanly.
_shared_client: httpx.AsyncClient | None = None

def _get_shared_client() -> httpx.AsyncClient:
    global _shared_client
    if _shared_client is None or _shared_client.is_closed:
        _shared_client = httpx.AsyncClient(timeout=60)
    return _shared_client

async def close_shared_client() -> None:
    global _shared_client
    if _shared_client is not None and not _shared_client.is_closed:
        await _shared_client.aclose()
        _shared_client = None

class StorageClient:
    def __init__(self, client: httpx.AsyncClient | None = None):
        self.client = client or _get_shared_client()
        self.base = settings.SUPABASE_URL.rstrip("/")
        self.bucket = settings.SUPABASE_STORAGE_BUCKET
        self.headers = {"Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}", "apikey": settings.SUPABASE_SERVICE_ROLE_KEY}

    async def upload(self, path: str, data: bytes, content_type: str) -> str:
        url = f"{self.base}/storage/v1/object/{self.bucket}/{path}"
        response = await self.client.post(url, content=data, headers={**self.headers, "Content-Type": content_type, "x-upsert": "true"})
        response.raise_for_status()
        return path

    async def signed_url(self, path: str, expires: int = 300, *, download_name: str | None = None) -> str:
        """Create a presigned URL. *download_name* makes the browser save the
        object under that name (an extra query parameter on the signed URL)."""
        url = f"{self.base}/storage/v1/object/sign/{self.bucket}/{path}"
        response = await self.client.post(url, json={"expiresIn": expires}, headers={**self.headers, "Content-Type": "application/json"})
        response.raise_for_status()
        payload = response.json()
        signed = payload.get("signedURL") or payload.get("signedUrl")
        if not signed:
            raise ValueError("Storage provider response is missing the signed URL")
        if signed.startswith("/"):
            signed = f"{self.base}/storage/v1{signed}"
        if download_name:
            signed += f"{'&' if '?' in signed else '?'}download={quote(download_name, safe='')}"
        return signed

    async def delete(self, path: str) -> None:
        """Delete an object from Supabase Storage.

        Uses DELETE /storage/v1/object/{bucket} with bucket-relative prefixes,
        which is the correct Supabase Storage API endpoint."""
        url = f"{self.base}/storage/v1/object/{self.bucket}"
        response = await self.client.request("DELETE", url, json={"prefixes": [path]}, headers={**self.headers, "Content-Type": "application/json"})
        response.raise_for_status()

    async def download(self, path: str) -> bytes:
        url = f"{self.base}/storage/v1/object/{self.bucket}/{path}"
        response = await self.client.get(url, headers=self.headers)
        response.raise_for_status()
        return response.content

def is_missing_object_error(exc: Exception) -> bool:
    """True when the provider says the object does not exist. Supabase reports
    this as HTTP 400 with a ``not_found`` body on some endpoints/versions."""
    if not isinstance(exc, httpx.HTTPStatusError):
        return False
    if exc.response.status_code == 404:
        return True
    body = exc.response.text.lower()
    return exc.response.status_code == 400 and ("not_found" in body or "not found" in body)


def safe_storage_path(material_id, filename: str) -> str:
    """Build an object key from a user-supplied filename.

    Supabase Storage rejects keys with non-ASCII and several punctuation
    characters, and `#`/`?`/`%` would be misread in the request URL. The
    original name is kept in ``Material.filename`` for display and download.
    """
    name = PurePosixPath(filename.replace("\\", "/")).name
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_name)
    stem, dot, extension = clean.rpartition(".")
    if not dot:
        stem, extension = clean, ""
    stem = stem.strip("._")[:120] or "file"
    return f"materials/{material_id}/{stem}{dot}{extension}"
