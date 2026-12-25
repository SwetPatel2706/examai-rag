"""Log setup: every line of a request carries the ID the client also gets in
``X-Request-ID``, so a reported error can be found in the logs."""
import logging
from contextvars import ContextVar

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

# ``extra=`` fields worth printing; the standard formatter drops them.
_CONTEXT_FIELDS = ("material_id", "stage", "version")


class ContextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        record.request_id = request_id_var.get()
        fields = [f"{name}={getattr(record, name)}" for name in _CONTEXT_FIELDS if hasattr(record, name)]
        record.context = f" ({' '.join(fields)})" if fields else ""
        return super().format(record)


def configure_logging(level: str) -> None:
    """Emit the ``app.*`` loggers at *level*. Only our own namespace is
    touched, so third-party loggers (httpx logs full URLs) stay quiet."""
    app_logger = logging.getLogger("app")
    app_logger.setLevel(level)
    if not app_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(ContextFormatter(
            "%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s%(context)s"
        ))
        app_logger.addHandler(handler)
