import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.db.session import get_db
from app.schemas.common import StandardResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("", response_model=StandardResponse)
def health_check():
    """The process is up. Used by the host to decide on restarts, so it does
    not depend on other services: restarting would not repair those."""
    return StandardResponse.ok(data={"status": "healthy", "environment": settings.APP_ENV})


@router.get("/dependencies", response_model=StandardResponse)
def health_dependencies(request: Request, db: Session = Depends(get_db)):
    """200 when the database answers, otherwise 503. The other services are
    not called: they are metered, and their settings are checked at startup."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.warning("Database health check failed: %s", type(exc).__name__)
        body = StandardResponse.error_response(
            code="DEPENDENCY_UNAVAILABLE",
            message="The database is not reachable.",
            request_id=getattr(request.state, "request_id", ""),
            details={"dependencies": {"database": "unreachable"}},
        )
        return JSONResponse(status_code=503, content=body.model_dump())
    return StandardResponse.ok(data={"status": "healthy", "dependencies": {"database": "reachable"}})
