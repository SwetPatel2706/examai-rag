"""Reject oversized request bodies before they are parsed.

FastAPI reads and parses the whole body before any dependency runs, so without
this an unauthenticated client could make the server spool uploads of any size.
"""
from fastapi import HTTPException
from fastapi.responses import JSONResponse

from app.schemas.common import StandardResponse, error_code
from app.services.material_ingestion_service import MAX_BYTES, MAX_BYTES_MESSAGE

DEFAULT_LIMIT = 1024 * 1024
# Room for the multipart boundaries and the subject_id field.
UPLOAD_LIMIT = MAX_BYTES + 64 * 1024
UPLOAD_PATH = "/api/materials"


class BodySizeLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_upload = scope["method"] == "POST" and scope["path"].rstrip("/") == UPLOAD_PATH
        limit = UPLOAD_LIMIT if is_upload else DEFAULT_LIMIT
        message = MAX_BYTES_MESSAGE if is_upload else "The request is too large"

        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            body = StandardResponse.error_response(
                code=error_code(413),
                message=message,
                request_id=scope.get("state", {}).get("request_id", ""),
            )
            await JSONResponse(status_code=413, content=body.model_dump())(scope, receive, send)
            return

        received = 0

        async def limited_receive():
            # Chunked bodies declare no length, so they are counted as they arrive.
            nonlocal received
            event = await receive()
            if event["type"] == "http.request":
                received += len(event.get("body", b""))
                if received > limit:
                    raise HTTPException(status_code=413, detail=message)
            return event

        await self.app(scope, limited_receive, send)
