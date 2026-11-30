from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx
import pytest
import respx
from payloads import API_KEY, BASE_URL, DETAIL, SEND_ID, SENT, SUMMARY

from entropost import AsyncEntropost, BatchFailed, BatchSent, EntropostError

pytestmark = pytest.mark.anyio


@pytest.fixture
async def client() -> AsyncIterator[AsyncEntropost]:
    async with AsyncEntropost(API_KEY, base_url=BASE_URL) as client:
        yield client


async def test_send(api: respx.MockRouter, client: AsyncEntropost) -> None:
    route = api.post("/v1/transactional/send").respond(
        202, json={**SENT, "status": "scheduled", "warning": "already scheduled"}
    )
    result = await client.emails.send(
        {"from": "Ada <a@example.com>", "to": "b@example.org", "subject": "s", "text": "t"},
        idempotency_key="k1",
    )
    request = route.calls.last.request
    assert request.headers["Authorization"] == f"Bearer {API_KEY}"
    assert request.headers["Idempotency-Key"] == "k1"
    assert json.loads(request.content)["from"] == {"email": "a@example.com", "name": "Ada"}
    assert result.status == "scheduled"
    assert result.warning == "already scheduled"


async def test_batch_mixed_results(api: respx.MockRouter, client: AsyncEntropost) -> None:
    api.post("/v1/transactional/send/batch").respond(
        200,
        json={
            "data": [
                {"index": 0, "error": {"code": "rate_limited", "message": "daily limit"}},
                {"index": 1, **SENT},
            ]
        },
    )
    items = await client.emails.batch(
        [
            {"from": "a@example.com", "to": "b@example.org", "subject": "1"},
            {"from": "a@example.com", "to": "c@example.org", "subject": "2"},
        ]
    )
    assert items[0] == BatchFailed(0, "rate_limited", "daily limit")
    assert isinstance(items[1], BatchSent)
    assert items[1].email.id == SEND_ID


async def test_get(api: respx.MockRouter, client: AsyncEntropost) -> None:
    api.get(f"/v1/transactional/sends/{SEND_ID}").respond(200, json=DETAIL)
    send = await client.emails.get(SEND_ID)
    assert send.deliveries[0].recipient == "ada@example.org"
    assert len(send.events) == 2


async def test_list(api: respx.MockRouter, client: AsyncEntropost) -> None:
    route = api.get("/v1/transactional/sends").respond(
        200, json={"sends": [SUMMARY], "next_cursor": ""}
    )
    page = await client.emails.list(last_event="none", cursor="c1")
    assert dict(route.calls.last.request.url.params) == {"last_event": "none", "cursor": "c1"}
    assert page.next_cursor is None
    assert page.sends[0].key_name == "Billing"


async def test_iterate_follows_next_cursor(api: respx.MockRouter, client: AsyncEntropost) -> None:
    pages = {
        None: {"sends": [{**SUMMARY, "id": "1"}], "next_cursor": "c2"},
        "c2": {"sends": [{**SUMMARY, "id": "2"}, {**SUMMARY, "id": "3"}]},
    }

    def page(request: httpx.Request) -> httpx.Response:
        assert request.url.params["tag"] == "category:receipt"
        return httpx.Response(200, json=pages[request.url.params.get("cursor")])

    route = api.get("/v1/transactional/sends").mock(side_effect=page)
    ids = [send.id async for send in client.emails.iterate(tag="category:receipt")]
    assert ids == ["1", "2", "3"]
    assert route.call_count == 2


async def test_cancel(api: respx.MockRouter, client: AsyncEntropost) -> None:
    api.post(f"/v1/transactional/sends/{SEND_ID}/cancel").respond(
        200, json={**SUMMARY, "status": "canceled"}
    )
    assert (await client.emails.cancel(SEND_ID)).status == "canceled"


async def test_cancel_409(api: respx.MockRouter, client: AsyncEntropost) -> None:
    api.post(f"/v1/transactional/sends/{SEND_ID}/cancel").respond(
        409, json={"error": {"code": "conflict", "message": "no longer scheduled"}}
    )
    with pytest.raises(EntropostError) as caught:
        await client.emails.cancel(SEND_ID)
    assert (caught.value.status, caught.value.code) == (409, "conflict")


async def test_429_reads_retry_after(api: respx.MockRouter, client: AsyncEntropost) -> None:
    api.get("/v1/transactional/sends").respond(
        429,
        headers={"Retry-After": "42"},
        json={"error": {"code": "rate_limited", "message": "slow down"}},
    )
    with pytest.raises(EntropostError) as caught:
        await client.emails.list()
    assert caught.value.retry_after == 42.0


async def test_closes_only_its_own_http_client() -> None:
    async with AsyncEntropost(API_KEY) as made:
        pass
    assert made._http.is_closed

    supplied = httpx.AsyncClient()
    async with AsyncEntropost(API_KEY, http_client=supplied):
        pass
    assert not supplied.is_closed
    await supplied.aclose()
