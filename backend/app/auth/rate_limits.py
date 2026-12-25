"""Rate limits on the endpoints that cost money (LLM calls) or can be guessed
at (login). The dependencies return the user, so routes use them in place of
``require_student`` / ``require_teacher``."""
from fastapi import Depends, Request

from app.auth.dependencies import require_student, require_teacher
from app.config import settings
from app.models.user import User
from app.utils.rate_limit import SlidingWindowLimiter

chat_limiter = SlidingWindowLimiter(60)
generation_limiter = SlidingWindowLimiter(60 * 60)
login_failure_limiter = SlidingWindowLimiter(5 * 60)
login_ip_limiter = SlidingWindowLimiter(5 * 60)

ALL_LIMITERS = (chat_limiter, generation_limiter, login_failure_limiter, login_ip_limiter)


def limit_chat(user: User = Depends(require_student)) -> User:
    chat_limiter.hit(str(user.id), settings.RATE_LIMIT_CHAT_PER_MINUTE)
    return user


def limit_student_generation(user: User = Depends(require_student)) -> User:
    generation_limiter.hit(str(user.id), settings.RATE_LIMIT_GENERATION_PER_HOUR)
    return user


def limit_teacher_generation(user: User = Depends(require_teacher)) -> User:
    generation_limiter.hit(str(user.id), settings.RATE_LIMIT_GENERATION_PER_HOUR)
    return user


def check_login_allowed(request: Request, email: str) -> None:
    """The IP is only as reliable as the proxy headers uvicorn trusts, so the
    per-address failure count is what actually stops password guessing."""
    client_ip = request.client.host if request.client else "unknown"
    login_ip_limiter.hit(client_ip, settings.RATE_LIMIT_LOGIN_PER_IP)
    login_failure_limiter.check(email.lower().strip(), settings.RATE_LIMIT_LOGIN_FAILURES)


def record_login_failure(email: str) -> None:
    login_failure_limiter.record(email.lower().strip())
