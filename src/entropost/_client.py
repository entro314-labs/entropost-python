"""The synchronous and asynchronous clients."""

from __future__ import annotations

import base64
import re
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from types import TracebackType
from typing import TypeVar
from urllib.parse import quote

import httpx

from ._errors import EntropostError
from ._models import (
    AddressInput,
    AddressParam,
    AttachmentParam,
    BatchItem,
    LastEventFilter,
    ListResult,
    Send,
    SendParams,
    SendResult,
    SendSummary,
    parse_batch,
    parse_list,
    parse_send,
    parse_send_result,
    parse_send_summary,
)

DEFAULT_BASE_URL = "https://api.entropost.com"
"""The API's address when ``base_url`` is not given."""

DEFAULT_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
"""The timeout of the HTTP client made when none is given. A batch of 100 emails is sent one by one
before the server answers, so reads get a minute."""

_T = TypeVar("_T")

_SEND = "/v1/transactional/send"
_BATCH = "/v1/transactional/send/batch"
_SENDS = "/v1/transactional/sends"


# --- Building requests ----------------------------------------------------------------------------

_NAMED_ADDRESS = re.compile(r"^(.*?)\s*<([^<>]+)>$")


def _address(value: AddressInput) -> dict[str, str]:
    """Reads ``"a@b"``, ``"Ada <a@b>"`` or ``'"Ada L." <a@b>'`` into the wire address; a dict is
    passed through with an empty name dropped."""
    if not isinstance(value, str):
        return _wire_address(value)
    text = value.strip()
    match = _NAMED_ADDRESS.match(text)
    if match is None:
        return {"email": text}
    name = match[1].strip()
    if len(name) >= 2 and name.startswith('"') and name.endswith('"'):
        name = name[1:-1]
    return {"email": match[2].strip(), "name": name} if name else {"email": match[2].strip()}


def _wire_address(value: AddressParam) -> dict[str, str]:
    name = value.get("name")
    return {"email": value["email"], "name": name} if name else {"email": value["email"]}


def _addresses(value: AddressInput | Sequence[AddressInput]) -> list[dict[str, str]]:
    if isinstance(value, (str, dict)):
        return [_address(value)]
    return [_address(item) for item in value]


def _attachment(value: AttachmentParam) -> dict[str, str]:
    content = value["content"]
    wire = {
        "filename": value["filename"],
        "content_base64": content
        if isinstance(content, str)
        else base64.b64encode(content).decode("ascii"),
    }
    if "content_type" in value:
        wire["content_type"] = value["content_type"]
    return wire


def _timestamp(value: datetime | str) -> str:
    if isinstance(value, str):
        return value
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("scheduled_at must be timezone-aware, e.g. datetime.now(timezone.utc)")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _send_body(params: SendParams) -> dict[str, object]:
    """Builds the wire body, leaving unset optionals out (the server refuses unknown fields)."""
    body: dict[str, object] = {"from": _address(params["from"]), "subject": params["subject"]}
    if "to" in params:
        body["to"] = _addresses(params["to"])
    if "cc" in params:
        body["cc"] = _addresses(params["cc"])
    if "bcc" in params:
        body["bcc"] = _addresses(params["bcc"])
    if "reply_to" in params:
        body["reply_to"] = _address(params["reply_to"])
    if "text" in params:
        body["text"] = params["text"]
    if "html" in params:
        body["html"] = params["html"]
    if "attachments" in params:
        body["attachments"] = [_attachment(item) for item in params["attachments"]]
    if "tags" in params:
        body["tags"] = [{"name": tag["name"], "value": tag["value"]} for tag in params["tags"]]
    if "scheduled_at" in params:
        body["scheduled_at"] = _timestamp(params["scheduled_at"])
    return body


def _idempotency(key: str | None) -> dict[str, str]:
    return {} if key is None else {"Idempotency-Key": key}


def _send_path(email_id: str, suffix: str = "") -> str:
    return f"{_SENDS}/{quote(email_id, safe='')}{suffix}"


def _list_query(
    last_event: LastEventFilter | None,
    key_id: str | None,
    tag: str | None,
    q: str | None,
    limit: int | None,
    cursor: str | None,
) -> dict[str, str]:
    query = {
        "last_event": last_event,
        "key_id": key_id,
        "tag": tag,
        "q": q,
        "limit": None if limit is None else str(limit),
        "cursor": cursor,
    }
    return {name: value for name, value in query.items() if value is not None}


# --- Reading answers ------------------------------------------------------------------------------


def _retry_after(value: str | None) -> float | None:
    """Reads ``Retry-After`` as delay-seconds or an HTTP date; ``None`` if absent or unreadable."""
    if value is None or not value.strip():
        return None
    text = value.strip()
    if text.isdigit():
        return float(text)
    try:
        at = parsedate_to_datetime(text)
    except (TypeError, ValueError):  # Python 3.10 raises TypeError on a malformed date
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return max(0.0, (at - datetime.now(timezone.utc)).total_seconds())


def _error(response: httpx.Response) -> EntropostError:
    """Reads an error answer: ``{"error": {"code", "message"}}``, or what is there when not."""
    text = response.text
    code = "unknown_error"
    message = text.strip() or response.reason_phrase or f"HTTP {response.status_code}"
    try:
        parsed: object = response.json()
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, dict):
            if isinstance(error.get("code"), str) and error["code"]:
                code = error["code"]
            if isinstance(error.get("message"), str) and error["message"]:
                message = error["message"]
    return EntropostError(
        response.status_code, code, message, _retry_after(response.headers.get("Retry-After"))
    )


def _decode(response: httpx.Response, parse: Callable[[object], _T]) -> _T:
    """Returns a 2xx answer (200 or 202) parsed, or raises the error answer."""
    if not response.is_success:
        raise _error(response)
    try:
        return parse(response.json())
    except ValueError as err:
        raise EntropostError(
            response.status_code,
            "invalid_response",
            f"unexpected answer to {response.request.method} {response.request.url.path}: {err}",
        ) from err


def _headers(api_key: str) -> dict[str, str]:
    if not api_key.strip():
        raise ValueError("an API key is required")
    return {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}


# --- Synchronous ----------------------------------------------------------------------------------


class Emails:
    """Sending mail and reading the send log. Reach it as ``Entropost.emails``."""

    def __init__(self, client: Entropost) -> None:
        self._client = client

    def send(self, params: SendParams, *, idempotency_key: str | None = None) -> SendResult:
        """Sends one email (or schedules it, with ``scheduled_at``).

        Returns on HTTP 200 and on HTTP 202; a 202 result carries ``warning`` and must not be sent
        again. ``idempotency_key`` (up to 200 characters) makes a retry answer with the first
        attempt instead of sending twice.

        Raises:
            EntropostError: On an error answer.
            ValueError: When ``scheduled_at`` is a naive datetime.
        """
        return self._client._request(
            "POST",
            _SEND,
            parse_send_result,
            json=_send_body(params),
            headers=_idempotency(idempotency_key),
        )

    def batch(
        self, emails: Sequence[SendParams], *, idempotency_key: str | None = None
    ) -> tuple[BatchItem, ...]:
        """Sends 1 to 100 emails in one request; each is answered on its own, in order.

        Every email is checked before any is sent (a bad one fails the whole request with 400), and
        the batch must fit the key's budget (429). With ``idempotency_key`` (up to 196 characters)
        email ``i`` is retried safely as ``key:i``.
        """
        return self._client._request(
            "POST",
            _BATCH,
            parse_batch,
            json=[_send_body(email) for email in emails],
            headers=_idempotency(idempotency_key),
        )

    def get(self, email_id: str) -> Send:
        """Reads one send with its events and deliveries. Needs a full-access key."""
        return self._client._request("GET", _send_path(email_id), parse_send)

    def list(
        self,
        *,
        last_event: LastEventFilter | None = None,
        key_id: str | None = None,
        tag: str | None = None,
        q: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> ListResult:
        """Reads one page of the send log, newest first. Needs a full-access key.

        Args:
            last_event: Keeps sends whose latest event is this type; ``"none"`` keeps sends
                without one yet.
            key_id: Keeps sends made with this API key (its id).
            tag: Keeps sends carrying this tag, as ``"name:value"``.
            q: Matches the subject, the From or any recipient.
            limit: Page size, 1 to 100; the server's default is 50.
            cursor: The ``next_cursor`` of the page before.
        """
        query = _list_query(last_event, key_id, tag, q, limit, cursor)
        return self._client._request("GET", _SENDS, parse_list, params=query)

    def iterate(
        self,
        *,
        last_event: LastEventFilter | None = None,
        key_id: str | None = None,
        tag: str | None = None,
        q: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> Iterator[SendSummary]:
        """Yields every send that matches, following ``next_cursor`` page by page."""
        while True:
            page = self.list(
                last_event=last_event, key_id=key_id, tag=tag, q=q, limit=limit, cursor=cursor
            )
            yield from page.sends
            if page.next_cursor is None:
                return
            cursor = page.next_cursor

    def cancel(self, email_id: str) -> SendSummary:
        """Cancels a scheduled send. Needs a full-access key.

        Raises:
            EntropostError: With status 409 once the send is no longer scheduled.
        """
        return self._client._request("POST", _send_path(email_id, "/cancel"), parse_send_summary)


class Entropost:
    """A client of the Entropost transactional API.

    Args:
        api_key: A transactional API key (``eptx_...``) from the dashboard.
        base_url: The API's address.
        http_client: The ``httpx.Client`` to send through. The caller keeps ownership of a client
            it passes; one made here (with :data:`DEFAULT_TIMEOUT`) is closed by :meth:`close`.

    Example:
        >>> with Entropost(os.environ["ENTROPOST_API_KEY"]) as entropost:
        ...     sent = entropost.emails.send({
        ...         "from": "Example <receipts@example.com>",
        ...         "to": "ada@example.org",
        ...         "subject": "Your receipt",
        ...         "text": "Thanks!",
        ...     })
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._headers = _headers(api_key)
        self._base_url = base_url.rstrip("/")
        self._http = (
            http_client if http_client is not None else httpx.Client(timeout=DEFAULT_TIMEOUT)
        )
        self._owns_http = http_client is None
        self.emails = Emails(self)

    def _request(
        self,
        method: str,
        path: str,
        parse: Callable[[object], _T],
        *,
        json: object = None,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> _T:
        response = self._http.request(
            method,
            self._base_url + path,
            json=json,
            params=params,
            headers={**self._headers, **(headers or {})},
        )
        return _decode(response, parse)

    def close(self) -> None:
        """Closes the HTTP client if this client made it."""
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> Entropost:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()


# --- Asynchronous ---------------------------------------------------------------------------------


class AsyncEmails:
    """The ``emails`` resource of :class:`AsyncEntropost`; see :class:`Emails`."""

    def __init__(self, client: AsyncEntropost) -> None:
        self._client = client

    async def send(self, params: SendParams, *, idempotency_key: str | None = None) -> SendResult:
        """See :meth:`Emails.send`."""
        return await self._client._request(
            "POST",
            _SEND,
            parse_send_result,
            json=_send_body(params),
            headers=_idempotency(idempotency_key),
        )

    async def batch(
        self, emails: Sequence[SendParams], *, idempotency_key: str | None = None
    ) -> tuple[BatchItem, ...]:
        """See :meth:`Emails.batch`."""
        return await self._client._request(
            "POST",
            _BATCH,
            parse_batch,
            json=[_send_body(email) for email in emails],
            headers=_idempotency(idempotency_key),
        )

    async def get(self, email_id: str) -> Send:
        """See :meth:`Emails.get`."""
        return await self._client._request("GET", _send_path(email_id), parse_send)

    async def list(
        self,
        *,
        last_event: LastEventFilter | None = None,
        key_id: str | None = None,
        tag: str | None = None,
        q: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> ListResult:
        """See :meth:`Emails.list`."""
        query = _list_query(last_event, key_id, tag, q, limit, cursor)
        return await self._client._request("GET", _SENDS, parse_list, params=query)

    async def iterate(
        self,
        *,
        last_event: LastEventFilter | None = None,
        key_id: str | None = None,
        tag: str | None = None,
        q: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> AsyncIterator[SendSummary]:
        """See :meth:`Emails.iterate`."""
        while True:
            page = await self.list(
                last_event=last_event, key_id=key_id, tag=tag, q=q, limit=limit, cursor=cursor
            )
            for send in page.sends:
                yield send
            if page.next_cursor is None:
                return
            cursor = page.next_cursor

    async def cancel(self, email_id: str) -> SendSummary:
        """See :meth:`Emails.cancel`."""
        return await self._client._request(
            "POST", _send_path(email_id, "/cancel"), parse_send_summary
        )


class AsyncEntropost:
    """The asynchronous client; the same as :class:`Entropost` with ``async`` methods, an
    ``httpx.AsyncClient``, :meth:`aclose` and ``async with``."""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._headers = _headers(api_key)
        self._base_url = base_url.rstrip("/")
        self._http = (
            http_client if http_client is not None else httpx.AsyncClient(timeout=DEFAULT_TIMEOUT)
        )
        self._owns_http = http_client is None
        self.emails = AsyncEmails(self)

    async def _request(
        self,
        method: str,
        path: str,
        parse: Callable[[object], _T],
        *,
        json: object = None,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> _T:
        response = await self._http.request(
            method,
            self._base_url + path,
            json=json,
            params=params,
            headers={**self._headers, **(headers or {})},
        )
        return _decode(response, parse)

    async def aclose(self) -> None:
        """Closes the HTTP client if this client made it."""
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> AsyncEntropost:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()
