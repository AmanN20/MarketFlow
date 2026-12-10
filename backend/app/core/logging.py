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
    "address_std",
    "city",
    "state",
    "zip5",
    "email",
    "phone",
    "partner_customer_id",
    "policy_number",
    "customer_id",
}


def redact_pii(_, __, event_dict: dict) -> dict:
    """Ensure no personal data is ever emitted to application logs."""
    return _redact_value(event_dict)


def _redact_value(value):
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if str(key).lower() in PII_KEYS else _redact_value(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_value(item) for item in value)
    return value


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
