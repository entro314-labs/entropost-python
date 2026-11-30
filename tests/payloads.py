"""API answers as the server writes them, shared by the client tests."""

from __future__ import annotations

from typing import Any

BASE_URL = "https://api.entropost.test"
API_KEY = "eptx_" + "ab" * 32

SEND_ID = "0196a3b0-0000-7000-8000-000000000001"

SENT: dict[str, Any] = {
    "id": SEND_ID,
    "status": "sent",
    "subject": "Your receipt",
    "created_at": "2026-11-25T08:41:10.123456789Z",
    "sent_at": "2026-11-25T08:41:11Z",
}

SUMMARY: dict[str, Any] = {
    "id": SEND_ID,
    "domain_id": "0196a3b0-0000-7000-8000-0000000000d1",
    "api_key_id": "0196a3b0-0000-7000-8000-0000000000k1",
    "key_name": "Billing",
    "from": "receipts@example.com",
    "to": ["ada@example.org"],
    "cc": None,
    "bcc": [],
    "subject": "Your receipt",
    "status": "sent",
    "created_at": "2026-11-25T08:41:10.5Z",
    "sent_at": "2026-11-25T08:41:11+02:00",
    "tags": [{"name": "category", "value": "receipt"}],
    "last_event": "email.bounced",
}

DETAIL: dict[str, Any] = {
    **SUMMARY,
    "scheduled_at": "2026-11-26T09:00:00Z",
    "events": [
        {
            "id": "e1",
            "email_id": SEND_ID,
            "type": "email.scheduled",
            "detail": "2026-11-26T09:00:00Z",
            "occurred_at": "2026-11-25T08:41:10Z",
        },
        {
            "id": "e2",
            "email_id": SEND_ID,
            "type": "email.bounced",
            "recipient": "ada@example.org",
            "dsn": "5.1.1",
            "detail": "550 5.1.1 user unknown",
            "occurred_at": "2026-11-26T09:00:05Z",
        },
    ],
    "deliveries": [
        {
            "recipient": "ada@example.org",
            "status": "bounced",
            "dsn": "5.1.1",
            "reason": "550 5.1.1 user unknown",
            "reported_at": "2026-11-26T09:00:05Z",
        }
    ],
}
