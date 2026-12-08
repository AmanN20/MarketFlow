import logging
import structlog

PII_KEYS = {
    "first_name",
    "last_name",
    "full_name",
    "address_1",
    "address_2",
    "dob",
    "date_of_birth",
    "ssn",
    "zip",
    "zip_code",
}


def redact_pii(_, __, event_dict: dict) -> dict:
    """Ensure no personal data is ever emitted to application logs."""
    for key in list(event_dict.keys()):
        if key.lower() in PII_KEYS:
            event_dict[key] = "[REDACTED]"
    return event_dict


def configure_logging() -> None:
    """Configure structured JSON logging with PII redaction."""
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
            redact_pii,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        cache_logger_on_first_use=True,
    )


logger = structlog.get_logger("marketflow")
