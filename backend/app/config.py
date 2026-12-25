import re
from typing import List, Literal
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDER_RE = re.compile(r"^TODO_", re.IGNORECASE)
_LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


def _is_local_url(url: str) -> bool:
    """Return True if *url* points to a local/loopback host."""
    try:
        from urllib.parse import urlparse
        host = urlparse(url).hostname or ""
        return host in _LOCAL_HOSTNAMES
    except Exception:
        return False


def _reject_blank_or_placeholder(name: str, value: str) -> str:
    """Raise ValueError when *value* is blank or starts with TODO_."""
    if not value or not value.strip():
        raise ValueError(f"{name} must not be blank")
    if _PLACEHOLDER_RE.match(value.strip()):
        raise ValueError(
            f"{name} contains a TODO_ placeholder — set a real value before starting the server"
        )
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env.local",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    APP_ENV: str = "local"
    LOG_LEVEL: str = "info"
    CORS_ORIGINS: str = "http://localhost:5173"

    @field_validator("LOG_LEVEL", mode="after")
    @classmethod
    def normalize_log_level(cls, v: str) -> str:
        level = v.strip().upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be debug, info, warning, error, or critical")
        return level

    # SameSite policy of the refresh cookie. Unset = "none" in production and
    # "lax" elsewhere: two *.onrender.com services are cross-site to each
    # other (onrender.com is on the Public Suffix List), so "lax" would never
    # be sent and every reload would log the user out. Set "lax" explicitly
    # when the frontend and API share a registrable domain.
    REFRESH_COOKIE_SAMESITE: Literal["lax", "strict", "none"] | None = None

    @field_validator("REFRESH_COOKIE_SAMESITE", mode="before")
    @classmethod
    def blank_samesite_means_default(cls, v):
        if isinstance(v, str):
            return v.strip().lower() or None
        return v

    @property
    def refresh_cookie_samesite(self) -> Literal["lax", "strict", "none"]:
        if self.REFRESH_COOKIE_SAMESITE:
            return self.REFRESH_COOKIE_SAMESITE
        return "none" if self.APP_ENV == "production" else "lax"

    @property
    def refresh_cookie_secure(self) -> bool:
        # Browsers reject SameSite=None cookies that are not Secure.
        return self.APP_ENV == "production" or self.refresh_cookie_samesite == "none"

    @property
    def cors_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    # ── Supabase / Postgres ────────────────────────────────────────────────
    SUPABASE_URL: str
    SUPABASE_ANON_KEY: str
    SUPABASE_SERVICE_ROLE_KEY: str
    DATABASE_URL: str
    # No default — must be explicitly configured; avoids silently using a
    # shared bucket that could be misconfigured in a new environment.
    SUPABASE_STORAGE_BUCKET: str

    @field_validator("SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY",
                     "DATABASE_URL", "SUPABASE_STORAGE_BUCKET", mode="before")
    @classmethod
    def reject_blank_or_placeholder(cls, v: str, info) -> str:
        val = _reject_blank_or_placeholder(info.field_name, v)
        if info.field_name == "SUPABASE_URL":
            # Supabase dashboard/project-ref values are commonly supplied
            # without a scheme; normalize them before enforcing HTTPS.
            if "://" not in val and "." not in val and "/" not in val:
                val = f"https://{val}.supabase.co"
            if not _is_local_url(val) and not val.startswith("https://"):
                raise ValueError(
                    f"{info.field_name} must use https:// for non-local hosts. "
                    "HTTP is only permitted for localhost/127.0.0.1 during local development."
                )
        return val

    # Only read by ``python -m app.seed``. No default: see resolve_seed_password.
    SEED_PASSWORD: str | None = None

    # ── Rate limits (counted in memory, per API process) ───────────────────
    RATE_LIMIT_CHAT_PER_MINUTE: int = Field(default=15, ge=1)
    RATE_LIMIT_GENERATION_PER_HOUR: int = Field(default=30, ge=1)
    # Failed logins allowed per e-mail address and client IP in five minutes (ten
    # times that per address from anywhere), and all login calls per client IP (a
    # whole classroom can share one).
    RATE_LIMIT_LOGIN_FAILURES: int = Field(default=10, ge=1)
    RATE_LIMIT_LOGIN_PER_IP: int = Field(default=200, ge=1)

    # ── Qdrant ────────────────────────────────────────────────────────────
    QDRANT_URL: str
    QDRANT_API_KEY: str
    QDRANT_COLLECTION: str = "exam_materials"
    # ge=1: zero or negative timeouts are never valid.
    QDRANT_TIMEOUT_SECONDS: int = Field(default=60, ge=1)

    @field_validator("QDRANT_URL", mode="before")
    @classmethod
    def require_https_for_remote_qdrant(cls, v: str) -> str:
        """Reject non-HTTPS Qdrant URLs when the host is not local/loopback."""
        if not v or not v.strip():
            raise ValueError("QDRANT_URL must not be blank")
        if not _is_local_url(v) and not v.startswith("https://"):
            raise ValueError(
                "QDRANT_URL must use https:// for non-local hosts. "
                "HTTP is only permitted for localhost/127.0.0.1 during local development."
            )
        return v

    # ── Embeddings / RAG ──────────────────────────────────────────────────
    EMBEDDING_MODEL: str = "all-MiniLM-L6-v2"
    # ge=1: at least one result; le=20: avoid runaway context windows.
    RAG_TOP_K: int = Field(default=8, ge=1, le=20)
    RAG_MAX_CONTEXT_CHARS: int = Field(default=18000, ge=1000, le=100000)
    # Quiz/flashcard generation needs breadth across the selected materials,
    # not just the few closest chunks a single question needs.
    RAG_GENERATION_TOP_K: int = Field(default=32, ge=1, le=60)
    RAG_GENERATION_MAX_CONTEXT_CHARS: int = Field(default=45000, ge=1000, le=200000)

    # ── Analytics policies (documented, tunable after demo data) ───────────
    # At-risk rule: a student is assessed once they have at least one attempt
    # in scope; at-risk = assessed AND (avg_score < AT_RISK_MIN_AVG_SCORE OR
    # completion_pct < AT_RISK_MIN_COMPLETION_PCT). Zero-attempt students are
    # never flagged.
    AT_RISK_MIN_AVG_SCORE: int = Field(default=60, ge=0, le=100)
    AT_RISK_MIN_COMPLETION_PCT: int = Field(default=50, ge=0, le=100)
    # Class-level weak-topic rule: a topic is "weak" when its aggregate
    # accuracy across attempts is below this threshold.
    WEAK_TOPIC_ACCURACY_THRESHOLD: int = Field(default=70, ge=0, le=100)

    # ── Gemini ────────────────────────────────────────────────────────────
    GEMINI_API_KEY: str
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_TIMEOUT_MS: int = Field(default=30000, ge=1000)
    # Opt-in local-dev debugging: logs LLM structured-output responses
    # (truncated, redacted). Forced off in any non-local APP_ENV.
    LLM_DEBUG_LOGGING: bool = False

    @field_validator("LLM_DEBUG_LOGGING", mode="after")
    @classmethod
    def gate_llm_debug_logging_to_local(cls, v: bool, info) -> bool:
        if v and info.data.get("APP_ENV") != "local":
            return False
        return v

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        """Guard rails that only apply in production.

        Currently: reject TODO_ placeholders in GEMINI_MODEL. Live model-name
        verification against the Gemini models endpoint is intentionally out
        of scope here — it needs a client round-trip, not a settings check.
        """
        if self.APP_ENV == "production":
            # Reject TODO_ placeholders in Gemini model name.
            if _PLACEHOLDER_RE.match(self.GEMINI_MODEL.strip()):
                raise ValueError(
                    "GEMINI_MODEL contains a TODO_ placeholder — "
                    "set a verified model name before deploying to production."
                )
        return self


settings = Settings()
