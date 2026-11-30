from __future__ import annotations

import base64
import hashlib
import hmac
import time
from datetime import datetime, timezone

import pytest

from entropost import Tag, WebhookVerificationError, verify_webhook

KEY = b"entropost-python-sdk-test-key-32b"
SECRET = "whsec_" + base64.b64encode(KEY).decode()
MESSAGE_ID = "msg_0196a3b0-0000-7000-8000-0000000000e1"
PAYLOAD = (
    '{"type":"email.bounced","created_at":"2026-11-25T08:41:12Z","data":{'
    '"email_id":"0196a3b0-0000-7000-8000-000000000001","from":"receipts@example.com",'
    '"to":["ada@example.org"],"cc":[],"bcc":[],"subject":"Your receipt","key_name":"Billing",'
    '"created_at":"2026-11-25T08:41:10Z","tags":[{"name":"category","value":"receipt"}],'
    '"recipient":"ada@example.org","dsn":"5.1.1","detail":"550 5.1.1 user unknown"}}'
)
# What the server's standardwebhooks.Sign returns for KEY, MESSAGE_ID, GO_TIMESTAMP and PAYLOAD,
# computed by running that function's code under Go 1.27.4.
GO_TIMESTAMP = "1795596072"  # 2026-11-25T08:41:12Z
GO_SIGNATURE = "v1,4RPPGDDYAIP+61D2TjcpnyQ1jFwlN42vcmKXyXkliD0="


def sign(key: bytes, message_id: str, timestamp: str, payload: str) -> str:
    """standardwebhooks.Sign: v1,<base64 HMAC-SHA256 of "{id}.{timestamp}.{payload}">."""
    mac = hmac.new(key, f"{message_id}.{timestamp}.{payload}".encode(), hashlib.sha256)
    return "v1," + base64.b64encode(mac.digest()).decode()


def headers(timestamp: str, signature: str) -> dict[str, str]:
    return {
        "webhook-id": MESSAGE_ID,
        "webhook-timestamp": timestamp,
        "webhook-signature": signature,
    }


def now() -> str:
    return str(int(time.time()))


def test_the_test_signer_matches_go() -> None:
    assert sign(KEY, MESSAGE_ID, GO_TIMESTAMP, PAYLOAD) == GO_SIGNATURE


def test_verifies_the_go_vector(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "time", lambda: float(GO_TIMESTAMP) + 299)
    event = verify_webhook(PAYLOAD.encode(), headers(GO_TIMESTAMP, GO_SIGNATURE), SECRET)
    assert event.type == "email.bounced"
    assert event.created_at == datetime(2026, 11, 25, 8, 41, 12, tzinfo=timezone.utc)
    assert event.data.from_ == "receipts@example.com"
    assert event.data.to == ("ada@example.org",)
    assert event.data.tags == (Tag("category", "receipt"),)
    assert event.data.recipient == "ada@example.org"
    assert event.data.dsn == "5.1.1"
    assert event.data.scheduled_at is None


def test_accepts_str_payload_and_any_header_case() -> None:
    timestamp = now()
    signature = sign(KEY, MESSAGE_ID, timestamp, PAYLOAD)
    event = verify_webhook(
        PAYLOAD,
        {"Webhook-Id": MESSAGE_ID, "WEBHOOK-TIMESTAMP": timestamp, "Webhook-Signature": signature},
        "  " + SECRET + "\n",
    )
    assert event.data.email_id == "0196a3b0-0000-7000-8000-000000000001"


def test_any_v1_entry_may_match() -> None:
    timestamp = now()
    good = sign(KEY, MESSAGE_ID, timestamp, PAYLOAD)
    other = sign(b"rotated-away", MESSAGE_ID, timestamp, PAYLOAD)
    value = good.removeprefix("v1,")
    signature = f"v2,{value} {other}  v1 nonsense,x v1,é {good}"
    assert verify_webhook(PAYLOAD, headers(timestamp, signature), SECRET).type == "email.bounced"


def test_a_non_v1_entry_never_matches() -> None:
    timestamp = now()
    value = sign(KEY, MESSAGE_ID, timestamp, PAYLOAD).removeprefix("v1,")
    with pytest.raises(WebhookVerificationError, match="signature verification failed"):
        verify_webhook(PAYLOAD, headers(timestamp, f"v2,{value}"), SECRET)


@pytest.mark.parametrize(
    ("payload", "secret", "message_id"),
    [
        (PAYLOAD.replace("5.1.1", "2.0.0"), SECRET, MESSAGE_ID),  # tampered body
        (PAYLOAD, "whsec_" + base64.b64encode(b"another key").decode(), MESSAGE_ID),
        (PAYLOAD, SECRET, "msg_other"),  # the id is signed too
    ],
)
def test_refuses_tampering(payload: str, secret: str, message_id: str) -> None:
    timestamp = now()
    signed = headers(timestamp, sign(KEY, MESSAGE_ID, timestamp, PAYLOAD))
    signed["webhook-id"] = message_id
    with pytest.raises(WebhookVerificationError, match="signature verification failed"):
        verify_webhook(payload, signed, secret)


@pytest.mark.parametrize("offset", [-301, 301])
def test_refuses_a_timestamp_outside_the_tolerance(offset: int) -> None:
    timestamp = str(int(time.time()) + offset)
    signature = sign(KEY, MESSAGE_ID, timestamp, PAYLOAD)
    with pytest.raises(WebhookVerificationError, match="tolerance"):
        verify_webhook(PAYLOAD, headers(timestamp, signature), SECRET)


def test_tolerance_is_configurable() -> None:
    timestamp = str(int(time.time()) - 3600)
    signature = sign(KEY, MESSAGE_ID, timestamp, PAYLOAD)
    event = verify_webhook(PAYLOAD, headers(timestamp, signature), SECRET, tolerance=7200)
    assert event.type == "email.bounced"


@pytest.mark.parametrize("missing", ["webhook-id", "webhook-timestamp", "webhook-signature"])
def test_refuses_a_missing_header(missing: str) -> None:
    timestamp = now()
    signed = headers(timestamp, sign(KEY, MESSAGE_ID, timestamp, PAYLOAD))
    signed[missing] = "  "
    with pytest.raises(WebhookVerificationError, match="missing"):
        verify_webhook(PAYLOAD, signed, SECRET)
    del signed[missing]
    with pytest.raises(WebhookVerificationError, match="missing"):
        verify_webhook(PAYLOAD, signed, SECRET)


@pytest.mark.parametrize("timestamp", ["1795596072.5", "1_795_596_072", "abc", "٣"])
def test_refuses_a_timestamp_that_is_not_an_integer(timestamp: str) -> None:
    with pytest.raises(WebhookVerificationError, match="invalid webhook timestamp"):
        verify_webhook(PAYLOAD, headers(timestamp, GO_SIGNATURE), SECRET)


def test_refuses_a_secret_that_is_not_base64() -> None:
    timestamp = now()
    signature = sign(KEY, MESSAGE_ID, timestamp, PAYLOAD)
    with pytest.raises(WebhookVerificationError, match="secret"):
        verify_webhook(PAYLOAD, headers(timestamp, signature), "whsec_not*base64")


def test_an_event_type_a_newer_server_adds_passes_through() -> None:
    timestamp = now()
    payload = PAYLOAD.replace("email.bounced", "email.opened")
    signature = sign(KEY, MESSAGE_ID, timestamp, payload)
    assert verify_webhook(payload, headers(timestamp, signature), SECRET).type == "email.opened"


def test_refuses_a_signed_body_that_is_not_an_event() -> None:
    timestamp = now()
    payload = '{"type":"email.bounced"}'
    signature = sign(KEY, MESSAGE_ID, timestamp, payload)
    with pytest.raises(WebhookVerificationError, match="not an event"):
        verify_webhook(payload, headers(timestamp, signature), SECRET)
