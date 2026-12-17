"""Send a single aggregate report through SendGrid's Mail Send API."""
from base64 import b64encode

import httpx
from email_validator import EmailNotValidError, validate_email

from app.core.config import settings
from app.db.models import Partner, Run


def _address(value) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return validate_email(value.strip(), check_deliverability=False,
                              allow_smtputf8=False).ascii_email
    except EmailNotValidError:
        return None


def delivery_options(partner: Partner) -> dict:
    contacts = partner.contacts_json or {}
    recipient = _address(contacts.get("email", contacts.get("primary_email")))
    issue = None
    if not partner.is_active:
        issue = "Email is unavailable for inactive partners."
    elif not recipient:
        issue = "Add a valid contact email in Partner Administration."
    elif not settings.sendgrid_api_key.strip() or not _address(settings.sendgrid_sender_email):
        issue = "Email delivery is not configured yet."
    return {"recipient": recipient, "issue": issue}


def send_pdf(run: Run, recipient: str, pdf: bytes) -> str:
    payload = {
        "personalizations": [{"to": [{"email": recipient}]}],
        "from": {"email": _address(settings.sendgrid_sender_email), "name": "MarketFlow"},
        "subject": f"MarketFlow run report | {run.status.replace('_', ' ')} | {run.id[:8]}",
        "content": [{"type": "text/plain", "value": (
            f"Attached is the PDF summary for run {run.id}.\n"
            f"Outcome: {run.status.replace('_', ' ')}.\n"
            "The report includes available stage counts and threshold checks."
        )}],
        "attachments": [{"content": b64encode(pdf).decode("ascii"), "type": "application/pdf",
                         "filename": f"run-{run.id}.pdf", "disposition": "attachment"}],
    }
    try:
        response = httpx.post(
            "https://api.sendgrid.com/v3/mail/send",
            headers={"Authorization": "Bearer " + settings.sendgrid_api_key.strip()},
            json=payload, timeout=12,
        )
    except httpx.HTTPError:
        return "UNKNOWN"
    return "ACCEPTED" if response.status_code == 202 else "REJECTED"
