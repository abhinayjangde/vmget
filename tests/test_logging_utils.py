import json
import logging

from vmget.logging_utils import JsonLogFormatter


def test_json_logs_redact_authentication_values():
    record = logging.LogRecord(
        "vmget",
        logging.INFO,
        __file__,
        1,
        "Request failed for https://example.com/?access_token=secret-token",
        (),
        None,
    )
    record.event_data = {
        "api_key": "secret-key",
        "details": "Authorization: Bearer secret-auth",
    }

    formatted = JsonLogFormatter().format(record)
    event = json.loads(formatted)

    assert "secret-token" not in formatted
    assert "secret-key" not in formatted
    assert "secret-auth" not in formatted
    assert event["context"]["api_key"] == "[REDACTED]"
    assert "[REDACTED]" in event["context"]["details"]
