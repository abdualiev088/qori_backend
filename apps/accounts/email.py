"""Sending email through Brevo's HTTP API.

Render's free plan blocks outbound SMTP (ports 25, 465, 587), so Django's SMTP
backend can't reach any mail server from there. Brevo's API goes over HTTPS.

Turn it on with EMAIL_BACKEND=apps.accounts.email.BrevoEmailBackend and
BREVO_API_KEY. The sender is DEFAULT_FROM_EMAIL ("Qori <address>"); the address
must be a sender verified in Brevo.
"""

import json
import logging
import os
import urllib.error
import urllib.request
from email.utils import parseaddr

from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger(__name__)

API_URL = "https://api.brevo.com/v3/smtp/email"


class BrevoEmailBackend(BaseEmailBackend):
    """Sends each message as one Brevo transactional email (plain text, plus HTML when attached)."""

    def __init__(self, api_key=None, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_key = api_key or os.environ.get("BREVO_API_KEY", "")

    def send_messages(self, email_messages):
        if not self.api_key:
            if self.fail_silently:
                return 0
            raise RuntimeError("BREVO_API_KEY is not set.")
        sent = 0
        for message in email_messages:
            try:
                self._send(message)
                sent += 1
            except Exception:
                logger.exception("Brevo did not accept the email to %s", message.to)
                if not self.fail_silently:
                    raise
        return sent

    def _send(self, message):
        name, address = parseaddr(message.from_email)
        payload = {
            "sender": {"email": address, **({"name": name} if name else {})},
            "to": [{"email": parseaddr(to)[1]} for to in message.to],
            "subject": message.subject,
            "textContent": message.body,
        }
        for content, mimetype in getattr(message, "alternatives", []):
            if mimetype == "text/html":
                payload["htmlContent"] = content
        if message.reply_to:
            payload["replyTo"] = {"email": parseaddr(message.reply_to[0])[1]}
        request = urllib.request.Request(
            API_URL,
            data=json.dumps(payload).encode(),
            headers={"api-key": self.api_key, "content-type": "application/json", "accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                response.read()
        except urllib.error.HTTPError as error:
            # Brevo explains what's wrong in the body (unverified sender, bad key...); the key itself is never in it.
            raise RuntimeError(f"Brevo answered {error.code}: {error.read()[:500].decode(errors='replace')}") from error
