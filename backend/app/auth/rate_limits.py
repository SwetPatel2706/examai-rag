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


def _login_keys(request: Request, email: str) -> tuple[str, str, str]:
    client_ip = request.client.host if request.client else "unknown"
    email = email.lower().strip()
    return client_ip, f"{email} {client_ip}", email


def check_login_allowed(request: Request, email: str) -> None:
    """Failures count per e-mail and client together, so that a stranger's wrong
    guesses do not lock the owner out. A client may be able to fake its IP
    (it comes from a proxy header), hence the higher limit per e-mail alone."""
    client_ip, pair, email = _login_keys(request, email)
    login_ip_limiter.hit(client_ip, settings.RATE_LIMIT_LOGIN_PER_IP)
    login_failure_limiter.check(pair, settings.RATE_LIMIT_LOGIN_FAILURES)
    login_failure_limiter.check(email, settings.RATE_LIMIT_LOGIN_FAILURES * 10)


def record_login_failure(request: Request, email: str) -> None:
    _, pair, email = _login_keys(request, email)
    login_failure_limiter.record(pair)
    login_failure_limiter.record(email)
