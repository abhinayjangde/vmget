"""Structured JSON logging configuration for vmget."""

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any

from vmget.utils import redact_sensitive_text


_SENSITIVE_CONTEXT_TERMS = (
    "token",
    "secret",
    "password",
    "passwd",
    "cookie",
    "credential",
    "signature",
    "session",
)


def _redact_context(value: Any, key: str = "") -> Any:
    normalized_key = key.lower().replace("-", "_")
    if (
        normalized_key in {
            "auth",
            "authorization",
            "proxy_authorization",
            "key",
            "api_key",
            "apikey",
            "sig",
            "code",
        }
        or normalized_key.endswith("_key")
        or any(term in normalized_key for term in _SENSITIVE_CONTEXT_TERMS)
    ):
        return "[REDACTED]"
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, dict):
        return {name: _redact_context(item, str(name)) for name, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_context(item) for item in value]
    return value


class JsonLogFormatter(logging.Formatter):
    """Format log records as one JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:
        event: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": redact_sensitive_text(record.getMessage()),
        }
        context = getattr(record, "event_data", None)
        if isinstance(context, dict):
            event["context"] = _redact_context(context)
        if record.exc_info:
            event["exception"] = redact_sensitive_text(
                self.formatException(record.exc_info)
            )
        return json.dumps(event, ensure_ascii=False, default=str)


class DynamicStderrHandler(logging.StreamHandler):
    """Write to the current stderr stream, including redirected CLI output."""

    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stderr
        super().emit(record)


def configure_logging(verbose: bool = False, quiet: bool = False) -> None:
    """Configure the vmget logger for structured stderr output."""
    logger = logging.getLogger("vmget")
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()

    handler = DynamicStderrHandler()
    handler.setFormatter(JsonLogFormatter())
    logger.addHandler(handler)
    logger.setLevel(
        logging.DEBUG if verbose else logging.ERROR if quiet else logging.WARNING
    )
    logger.propagate = False
