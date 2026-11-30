from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import Any

import httpx
import pytest
import respx
from payloads import API_KEY, BASE_URL, DETAIL, SEND_ID, SENT, SUMMARY

from entropost import (
    BatchFailed,
    BatchSent,
    Entropost,
    EntropostError,
    Send,
    SendSummary,
    Tag,
)

UTC = timezone.utc


@pytest.fixture
def client() -> Entropost:
    return Entropost(API_KEY, base_url=BASE_URL + "/")


def body_of(route: respx.Route) -> Any:
    return json.loads(route.calls.last.request.content)


def test_send_builds_the_wire_body(api: respx.MockRouter, client: Entropost) -> None:
    route = api.post("/v1/transactional/send").respond(200, json=SENT)

    result = client.emails.send(
        {
            "from": '"Example Receipts" <receipts@example.com>',
            "to": ["Ada <ada@example.org>", {"email": "grace@example.org", "name": ""}],
            "cc": "  carol@example.org ",
            "reply_to": {"email": "help@example.com", "name": "Help"},
            "subject": "Your receipt",
            "text": "Thanks",
            "html": "<p>Thanks</p>",
            "attachments": [
                {"filename": "a.pdf", "content": b"%PDF-1", "content_type": "application/pdf"},
                {"filename": "b.txt", "content": "aGk="},
            ],
            "tags": [{"name": "category", "value": "receipt"}],
            "scheduled_at": datetime(2026, 11, 26, 11, 0, tzinfo=timezone(timedelta(hours=2))),
        },
        idempotency_key="order-1042",
    )

    request = route.calls.last.request
    assert request.headers["Authorization"] == f"Bearer {API_KEY}"
    assert request.headers["Idempotency-Key"] == "order-1042"
    assert request.headers["Content-Type"] == "application/json"
    assert body_of(route) == {
        "from": {"email": "receipts@example.com", "name": "Example Receipts"},
        "to": [{"email": "ada@example.org", "name": "Ada"}, {"email": "grace@example.org"}],
        "cc": [{"email": "carol@example.org"}],
        "reply_to": {"email": "help@example.com", "name": "Help"},
        "subject": "Your receipt",
        "text": "Thanks",
        "html": "<p>Thanks</p>",
        "attachments": [
            {
                "filename": "a.pdf",
                "content_base64": base64.b64encode(b"%PDF-1").decode(),
                "content_type": "application/pdf",
            },
            {"filename": "b.txt", "content_base64": "aGk="},
        ],
        "tags": [{"name": "category", "value": "receipt"}],
        "scheduled_at": "2026-11-26T09:00:00Z",
    }
    assert result.id == SEND_ID
    assert result.status == "sent"
    assert result.warning is None
    assert result.created_at == datetime(2026, 11, 25, 8, 41, 10, 123456, tzinfo=UTC)
    assert result.sent_at == datetime(2026, 11, 25, 8, 41, 11, tzinfo=UTC)


def test_send_leaves_unset_fields_and_idempotency_out(
    api: respx.MockRouter, client: Entropost
) -> None:
    route = api.post("/v1/transactional/send").respond(200, json=SENT)
    client.emails.send(
        {"from": "a@example.com", "to": "b@example.org", "subject": "s", "text": "t"}
    )
    assert "Idempotency-Key" not in route.calls.last.request.headers
    assert body_of(route) == {
        "from": {"email": "a@example.com"},
        "to": [{"email": "b@example.org"}],
        "subject": "s",
        "text": "t",
    }


def test_send_202_returns_with_warning(api: respx.MockRouter, client: Entropost) -> None:
    api.post("/v1/transactional/send").respond(
        202,
        json={**SENT, "status": "uncertain", "sent_at": None, "warning": "the connection dropped"},
    )
    result = client.emails.send({"from": "a@example.com", "to": "b@example.org", "subject": "s"})
    assert result.status == "uncertain"
    assert result.warning == "the connection dropped"
    assert result.sent_at is None


def test_send_scheduled(api: respx.MockRouter, client: Entropost) -> None:
    route = api.post("/v1/transactional/send").respond(
        200, json={**SENT, "status": "scheduled", "sent_at": None}
    )
    result = client.emails.send(
        {
            "from": "a@example.com",
            "to": "b@example.org",
            "subject": "s",
            "text": "t",
            "scheduled_at": "2026-11-26T09:00:00Z",
        }
    )
    assert result.status == "scheduled"
    assert body_of(route)["scheduled_at"] == "2026-11-26T09:00:00Z"


def test_send_refuses_a_naive_scheduled_at(client: Entropost) -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        client.emails.send(
            {
                "from": "a@example.com",
                "to": "b@example.org",
                "subject": "s",
                "scheduled_at": datetime(2026, 11, 26, 9, 0),
            }
        )


def test_batch_mixed_results(api: respx.MockRouter, client: Entropost) -> None:
    route = api.post("/v1/transactional/send/batch").respond(
        200,
        json={
            "data": [
                {"index": 0, **SENT},
                {
                    "index": 1,
                    "error": {"code": "invalid_request", "message": "the mail server refused it"},
                },
                {"index": 2, **SENT, "status": "processing", "warning": "still in progress"},
            ]
        },
    )

    items = client.emails.batch(
        [
            {"from": "a@example.com", "to": "b@example.org", "subject": "1", "text": "t"},
            {"from": "a@example.com", "to": "c@example.org", "subject": "2", "text": "t"},
            {"from": "a@example.com", "to": "d@example.org", "subject": "3", "text": "t"},
        ],
        idempotency_key="import-77",
    )

    assert route.calls.last.request.headers["Idempotency-Key"] == "import-77"
    sent = body_of(route)
    assert isinstance(sent, list)
    assert [email["subject"] for email in sent] == ["1", "2", "3"]
    assert sent[1]["to"] == [{"email": "c@example.org"}]
    first, second, third = items
    assert isinstance(first, BatchSent)
    assert first.index == 0
    assert first.email.status == "sent"
    assert second == BatchFailed(1, "invalid_request", "the mail server refused it")
    assert isinstance(third, BatchSent)
    assert third.email.warning == "still in progress"


def test_get(api: respx.MockRouter, client: Entropost) -> None:
    api.get(f"/v1/transactional/sends/{SEND_ID}").respond(200, json=DETAIL)
    send = client.emails.get(SEND_ID)
    assert isinstance(send, Send)
    assert send.from_ == "receipts@example.com"
    assert send.to == ("ada@example.org",)
    assert send.cc == ()  # null on the wire
    assert send.tags == (Tag("category", "receipt"),)
    assert send.last_event == "email.bounced"
    assert send.created_at == datetime(2026, 11, 25, 8, 41, 10, 500000, tzinfo=UTC)
    assert send.sent_at == datetime(2026, 11, 25, 6, 41, 11, tzinfo=UTC)
    assert send.scheduled_at == datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
    assert [event.type for event in send.events] == ["email.scheduled", "email.bounced"]
    assert send.events[0].recipient is None
    assert send.events[1].dsn == "5.1.1"
    assert send.deliveries[0].status == "bounced"
    assert send.error is None


def test_get_escapes_the_id(api: respx.MockRouter, client: Entropost) -> None:
    route = api.get("/v1/transactional/sends/a%2Fb").respond(200, json=DETAIL)
    client.emails.get("a/b")
    assert route.called


def test_list_sends_the_filters(api: respx.MockRouter, client: Entropost) -> None:
    route = api.get("/v1/transactional/sends").respond(
        200,
        json={"sends": [{**SUMMARY, "last_event": "", "api_key_id": None}], "next_cursor": "c2"},
    )
    page = client.emails.list(
        last_event="email.bounced", key_id="k1", tag="category:receipt", q="ada", limit=10
    )
    assert dict(route.calls.last.request.url.params) == {
        "last_event": "email.bounced",
        "key_id": "k1",
        "tag": "category:receipt",
        "q": "ada",
        "limit": "10",
    }
    assert page.next_cursor == "c2"
    (summary,) = page.sends
    assert type(summary) is SendSummary
    assert summary.last_event is None
    assert summary.api_key_id is None


def test_list_without_filters_has_no_query(api: respx.MockRouter, client: Entropost) -> None:
    route = api.get("/v1/transactional/sends").respond(200, json={"sends": []})
    page = client.emails.list()
    assert route.calls.last.request.url.query == b""
    assert page.sends == ()
    assert page.next_cursor is None


def test_iterate_follows_next_cursor(api: respx.MockRouter, client: Entropost) -> None:
    pages = {
        None: {"sends": [{**SUMMARY, "id": "1"}, {**SUMMARY, "id": "2"}], "next_cursor": "c2"},
        "c2": {"sends": [{**SUMMARY, "id": "3"}], "next_cursor": "c3"},
        "c3": {"sends": [{**SUMMARY, "id": "4"}]},
    }

    def page(request: httpx.Request) -> httpx.Response:
        assert request.url.params["q"] == "ada"
        return httpx.Response(200, json=pages[request.url.params.get("cursor")])

    route = api.get("/v1/transactional/sends").mock(side_effect=page)
    assert [send.id for send in client.emails.iterate(q="ada")] == ["1", "2", "3", "4"]
    assert route.call_count == 3


def test_cancel(api: respx.MockRouter, client: Entropost) -> None:
    route = api.post(f"/v1/transactional/sends/{SEND_ID}/cancel").respond(
        200, json={**SUMMARY, "status": "canceled", "last_event": "email.canceled", "sent_at": None}
    )
    send = client.emails.cancel(SEND_ID)
    assert route.calls.last.request.content == b""
    assert send.status == "canceled"
    assert send.last_event == "email.canceled"


def test_cancel_409(api: respx.MockRouter, client: Entropost) -> None:
    api.post(f"/v1/transactional/sends/{SEND_ID}/cancel").respond(
        409,
        json={
            "error": {
                "code": "conflict",
                "message": "only a send that is still scheduled can be canceled",
            }
        },
    )
    with pytest.raises(EntropostError) as caught:
        client.emails.cancel(SEND_ID)
    assert caught.value.status == 409
    assert caught.value.code == "conflict"
    assert caught.value.message == "only a send that is still scheduled can be canceled"
    assert caught.value.retry_after is None


def test_429_reads_retry_after_seconds(api: respx.MockRouter, client: Entropost) -> None:
    api.post("/v1/transactional/send").respond(
        429,
        headers={"Retry-After": "17"},
        json={"error": {"code": "rate_limited", "message": "rate limit exceeded for this API key"}},
    )
    with pytest.raises(EntropostError) as caught:
        client.emails.send({"from": "a@example.com", "to": "b@example.org", "subject": "s"})
    assert caught.value.status == 429
    assert caught.value.code == "rate_limited"
    assert caught.value.retry_after == 17.0
    assert str(caught.value) == "429 rate_limited: rate limit exceeded for this API key"


def test_429_reads_retry_after_http_date(api: respx.MockRouter, client: Entropost) -> None:
    at = datetime.now(UTC) + timedelta(seconds=30)
    api.post("/v1/transactional/send/batch").respond(
        429, headers={"Retry-After": format_datetime(at, usegmt=True)}, json={}
    )
    with pytest.raises(EntropostError) as caught:
        client.emails.batch([{"from": "a@example.com", "to": "b@example.org", "subject": "s"}])
    assert caught.value.retry_after is not None
    assert 25 <= caught.value.retry_after <= 30
    assert caught.value.code == "unknown_error"


def test_error_without_json_body(api: respx.MockRouter, client: Entropost) -> None:
    api.get(f"/v1/transactional/sends/{SEND_ID}").respond(502, text="bad gateway\n")
    with pytest.raises(EntropostError) as caught:
        client.emails.get(SEND_ID)
    assert (caught.value.status, caught.value.code, caught.value.message) == (
        502,
        "unknown_error",
        "bad gateway",
    )
    assert caught.value.retry_after is None


def test_values_a_newer_server_adds_pass_through(api: respx.MockRouter, client: Entropost) -> None:
    event = {**DETAIL["events"][1], "type": "email.opened"}
    delivery = {**DETAIL["deliveries"][0], "status": "quarantined"}
    api.get(f"/v1/transactional/sends/{SEND_ID}").respond(
        200,
        json={
            **DETAIL,
            "status": "archived",
            "last_event": "email.opened",
            "events": [event],
            "deliveries": [delivery],
        },
    )
    send = client.emails.get(SEND_ID)
    assert send.status == "archived"
    assert send.last_event == "email.opened"
    assert send.events[0].type == "email.opened"
    assert send.deliveries[0].status == "quarantined"


def test_an_unknown_error_code_passes_through(api: respx.MockRouter, client: Entropost) -> None:
    api.post("/v1/transactional/send").respond(
        402, json={"error": {"code": "payment_required", "message": "the plan is paused"}}
    )
    with pytest.raises(EntropostError) as caught:
        client.emails.send({"from": "a@example.com", "to": "b@example.org", "subject": "s"})
    assert (caught.value.status, caught.value.code) == (402, "payment_required")


@pytest.mark.parametrize(
    ("answer", "field"),
    [
        ({k: v for k, v in DETAIL.items() if k != "id"}, "id"),  # a required field is missing
        ({**DETAIL, "status": 3}, "status"),  # the wrong JSON type
        ({**DETAIL, "events": {"id": "e1"}}, "events"),  # an object where an array belongs
        ([DETAIL], "send"),  # an array where an object belongs
    ],
)
def test_a_malformed_answer_is_an_error(
    api: respx.MockRouter, client: Entropost, answer: object, field: str
) -> None:
    api.get(f"/v1/transactional/sends/{SEND_ID}").respond(200, json=answer)
    with pytest.raises(EntropostError) as caught:
        client.emails.get(SEND_ID)
    assert caught.value.code == "invalid_response"
    assert field in caught.value.message


def test_an_api_key_is_required() -> None:
    with pytest.raises(ValueError, match="API key"):
        Entropost("  ")


def test_closes_only_its_own_http_client() -> None:
    with Entropost(API_KEY) as made:
        pass
    assert made._http.is_closed

    supplied = httpx.Client()
    with Entropost(API_KEY, http_client=supplied):
        pass
    assert not supplied.is_closed
    supplied.close()
