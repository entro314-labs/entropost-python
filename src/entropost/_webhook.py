"""Standard Webhooks verification, as the server's standardwebhooks.Verify does it."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import time
from collections.abc import Mapping

from ._errors import WebhookVerificationError
from ._models import ReceivedWebhookEvent, WebhookEvent, parse_webhook_event

WEBHOOK_TOLERANCE_SECONDS = 300
"""How far a delivery's ``webhook-timestamp`` may be from now before it is refused as a replay."""

_TIMESTAMP = re.compile(r"[+-]?[0-9]+")


def _header(headers: Mapping[str, str], name: str) -> str:
    for key, value in headers.items():
        if key.lower() == name:
            return value.strip()
    return ""


def verify_webhook(
    payload: bytes | str,
    headers: Mapping[str, str],
    secret: str,
    *,
    tolerance: float = WEBHOOK_TOLERANCE_SECONDS,
) -> WebhookEvent | ReceivedWebhookEvent:
    """Verifies a webhook delivery signed with the Standard Webhooks scheme and returns its event.

    The signed content is ``{webhook-id}.{webhook-timestamp}.{body}``, signed with HMAC-SHA256
    under the base64-decoded secret (after its ``whsec_`` prefix). ``webhook-signature`` holds one
    or more space-separated ``v1,<base64>`` entries; any one that matches is enough. A timestamp
    more than ``tolerance`` seconds from now, either way, is refused.

    Args:
        payload: The request body exactly as received; re-serialized JSON will not verify.
        headers: The request headers; names are matched case-insensitively.
        secret: The endpoint's signing secret, ``whsec_...``.
        tolerance: Seconds a delivery's timestamp may be from now.

    Raises:
        WebhookVerificationError: When a header is missing, the timestamp is not an integer or is
            out of range, the secret is not base64, no signature matches, or the verified body is
            not an event.

    Example:
        >>> event = verify_webhook(request.body, request.headers, os.environ["WEBHOOK_SECRET"])
        >>> if isinstance(event, ReceivedWebhookEvent):
        ...     file_letter(event.data.recipients, event.data.text)
        ... elif event.type == "email.bounced":
        ...     mark_bounced(event.data.recipient)
    """
    message_id = _header(headers, "webhook-id")
    timestamp = _header(headers, "webhook-timestamp")
    signature = _header(headers, "webhook-signature")
    if not message_id or not timestamp or not signature:
        raise WebhookVerificationError("missing webhook signature headers")
    # As Go's strconv.ParseInt reads it: an optional sign and ASCII digits, nothing else.
    if _TIMESTAMP.fullmatch(timestamp) is None:
        raise WebhookVerificationError("invalid webhook timestamp")
    if abs(time.time() - int(timestamp)) > tolerance:
        raise WebhookVerificationError("webhook timestamp is outside the accepted tolerance")
    encoded_key = secret.strip().removeprefix("whsec_")
    try:
        key = base64.b64decode(encoded_key, validate=True)
    except binascii.Error as err:
        raise WebhookVerificationError("the webhook secret is not a whsec_ base64 secret") from err

    body = payload.encode() if isinstance(payload, str) else payload
    signed = f"{message_id}.{timestamp}.".encode() + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest())
    verified = False
    for entry in signature.split():
        version, _, value = entry.partition(",")
        # Bytes, not str: compare_digest refuses a str with non-ASCII characters.
        if version == "v1" and hmac.compare_digest(expected, value.encode()):
            verified = True
            break
    if not verified:
        raise WebhookVerificationError("webhook signature verification failed")

    try:
        return parse_webhook_event(json.loads(body))
    except ValueError as err:
        raise WebhookVerificationError(f"the webhook body is not an event: {err}") from err
