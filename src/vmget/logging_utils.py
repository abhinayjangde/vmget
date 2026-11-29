"""Structured JSON logging configuration for vmget."""

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any


class JsonLogFormatter(logging.Formatter):
    """Format log records as one JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:
        event: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
        }
        context = getattr(record, "event_data", None)
        if isinstance(context, dict):
            event["context"] = context
        if record.exc_info:
            event["exception"] = self.formatException(record.exc_info)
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
