"""Request parameters (TypedDicts) and API answers (frozen dataclasses)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal, TypedDict, TypeVar

SendStatus = Literal["scheduled", "canceled", "processing", "sent", "failed", "uncertain"]
"""A send's own state at the mail server."""

EventType = Literal[
    "email.scheduled",
    "email.canceled",
    "email.sent",
    "email.failed",
    "email.uncertain",
    "email.delivered",
    "email.delivery_delayed",
    "email.bounced",
]
"""The type of a send's event, which is also the type of the webhook delivery about it."""

DeliveryStatus = Literal["delivered", "deferred", "bounced"]
"""What one recipient's mail server reported."""

LastEventFilter = EventType | Literal["none"]
"""The ``last_event`` filter of the send log: an event type, or ``"none"`` for sends without one."""

# Answer fields are typed ``<Literal> | str``: the Literals name the values this version knows,
# and a value a newer server adds passes through as a plain string instead of failing the read.


# --- Parameters -----------------------------------------------------------------------------------


class _AddressRequired(TypedDict):
    email: str


class AddressParam(_AddressRequired, total=False):
    """A mailbox: an address with an optional display name."""

    name: str


AddressInput = str | AddressParam
"""``"a@example.org"``, ``"Ada <a@example.org>"``, or ``{"email": ..., "name": ...}``."""


class _AttachmentRequired(TypedDict):
    filename: str
    content: bytes | str


class AttachmentParam(_AttachmentRequired, total=False):
    """A file attached to a send.

    ``content`` is the file's bytes, or a string that is already base64-encoded. ``content_type``
    is the file's media type; the server uses ``application/octet-stream`` when it is left out.
    """

    content_type: str


class TagParam(TypedDict):
    """A program's own label on a send: 1 to 256 letters, digits, ``_`` or ``-`` in each part."""

    name: str
    value: str


_SendRequired = TypedDict("_SendRequired", {"from": AddressInput, "subject": str})


class SendParams(_SendRequired, total=False):
    """One email to send.

    ``from`` must be one address on the API key's domain. Give at least one of ``to``, ``cc`` or
    ``bcc``, and ``text`` or ``html``. ``tags`` holds up to 10 labels. ``scheduled_at`` sends the
    email later (in the future, at most 30 days ahead); a ``datetime`` must be timezone-aware.
    """

    to: AddressInput | list[AddressInput]
    cc: AddressInput | list[AddressInput]
    bcc: AddressInput | list[AddressInput]
    reply_to: AddressInput
    text: str
    html: str
    attachments: list[AttachmentParam]
    tags: list[TagParam]
    scheduled_at: datetime | str


# --- Answers --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tag:
    """A program's own label on a send."""

    name: str
    value: str


@dataclass(frozen=True)
class SendResult:
    """The answer to a send.

    ``status`` is ``sent`` when the mail server took the message, or ``scheduled`` for a send
    scheduled for later. On an accepted-but-unconfirmed answer (HTTP 202) ``warning`` is set and
    says what ``status`` means: do not send again, the message may already be on its way.
    """

    id: str
    status: SendStatus | str
    subject: str
    created_at: datetime
    sent_at: datetime | None
    error: str | None
    warning: str | None


@dataclass(frozen=True)
class BatchSent:
    """An email of a batch that the server took: what a single send would have answered."""

    index: int
    email: SendResult


@dataclass(frozen=True)
class BatchFailed:
    """An email of a batch that the server refused, with the error a single send would have met."""

    index: int
    code: str
    message: str


BatchItem = BatchSent | BatchFailed
"""One email's outcome in a batch."""


@dataclass(frozen=True)
class SendSummary:
    """One send as the send log lists it.

    ``from_`` is the From address (empty for sends made before the send log existed).
    ``last_event`` is the type of the send's latest event, or ``None`` before it has one.
    """

    id: str
    domain_id: str
    api_key_id: str | None
    key_name: str
    from_: str
    to: tuple[str, ...]
    cc: tuple[str, ...]
    bcc: tuple[str, ...]
    subject: str
    status: SendStatus | str
    error: str | None
    created_at: datetime
    sent_at: datetime | None
    scheduled_at: datetime | None
    tags: tuple[Tag, ...]
    last_event: EventType | str | None


@dataclass(frozen=True)
class SendEvent:
    """One change in a send's fate."""

    id: str
    email_id: str
    type: EventType | str
    recipient: str | None
    dsn: str | None
    detail: str | None
    occurred_at: datetime


@dataclass(frozen=True)
class Delivery:
    """What the mail server's log last reported for one recipient."""

    recipient: str
    status: DeliveryStatus | str
    dsn: str
    reason: str
    reported_at: datetime


@dataclass(frozen=True)
class Send(SendSummary):
    """One send with its events (oldest first) and per-recipient deliveries."""

    events: tuple[SendEvent, ...] = ()
    deliveries: tuple[Delivery, ...] = ()


@dataclass(frozen=True)
class ListResult:
    """A page of the send log, newest first. ``next_cursor`` is ``None`` on the last page."""

    sends: tuple[SendSummary, ...]
    next_cursor: str | None


@dataclass(frozen=True)
class WebhookEventData:
    """What a webhook delivery says about the send.

    ``recipient`` and ``dsn`` are set on per-recipient events; ``detail`` is the mail server's
    reply, the error a failed or uncertain send met, or when a scheduled send goes.
    """

    email_id: str
    from_: str
    to: tuple[str, ...]
    cc: tuple[str, ...]
    bcc: tuple[str, ...]
    subject: str
    key_name: str
    created_at: datetime
    tags: tuple[Tag, ...]
    scheduled_at: datetime | None
    recipient: str | None
    dsn: str | None
    detail: str | None


@dataclass(frozen=True)
class WebhookEvent:
    """A webhook delivery about a send."""

    type: EventType | str
    created_at: datetime
    data: WebhookEventData


@dataclass(frozen=True)
class ReceivedAttachment:
    """A file that came with a received message."""

    id: str
    filename: str
    content_type: str
    size_bytes: int


@dataclass(frozen=True)
class ReceivedEmailData:
    """What an ``email.received`` delivery says about the message.

    ``recipients`` is where the message was delivered, with what follows the ``+``; it is right for
    forwarded mail too, where ``to`` names someone else. The sender is whoever the message says it
    is; treat its text as a stranger's.
    """

    email_id: str
    mailbox: str
    recipients: tuple[str, ...]
    from_: str
    from_name: str
    to: tuple[str, ...]
    cc: tuple[str, ...]
    subject: str
    message_id: str | None
    text: str
    text_truncated: bool
    attachments: tuple[ReceivedAttachment, ...]
    received_at: datetime


@dataclass(frozen=True)
class ReceivedWebhookEvent:
    """A webhook delivery about mail that reached a hosted mailbox."""

    type: Literal["email.received"]
    created_at: datetime
    data: ReceivedEmailData


# --- Decoding -------------------------------------------------------------------------------------
# Each decoder raises ValueError naming the field when the answer is not the documented shape.

_S = TypeVar("_S", bound=SendSummary)

_RFC3339 = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2})(?:\.(\d+))?([Zz]|[+-]\d{2}:\d{2})$"
)


def parse_time(value: str) -> datetime:
    """Reads an RFC 3339 timestamp as the server writes it (Go's RFC3339Nano).

    ``datetime.fromisoformat`` on Python 3.10 takes neither ``Z`` nor a fraction other than 3 or 6
    digits, so the fraction is cut or padded to microseconds and ``Z`` becomes ``+00:00``.
    """
    match = _RFC3339.match(value)
    if match is None:
        raise ValueError(f"not an RFC 3339 timestamp: {value!r}")
    fraction = (match[2] or "")[:6].ljust(6, "0")
    offset = "+00:00" if match[3] in ("Z", "z") else match[3]
    return datetime.fromisoformat(f"{match[1]}.{fraction}{offset}")


def _object(value: object, what: str) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"{what}: expected an object")
    return value


def _str(data: Mapping[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise ValueError(f"{key}: expected a string")
    return value


def _optional_str(data: Mapping[str, object], key: str) -> str | None:
    """A string that the server leaves out (or writes empty) when there is none."""
    value = data.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(f"{key}: expected a string")
    return value


def _int(data: Mapping[str, object], key: str) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{key}: expected an integer")
    return value


def _array(data: Mapping[str, object], key: str) -> list[object]:
    """An array; a Go nil slice arrives as ``null`` and reads as empty."""
    value = data.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{key}: expected an array")
    return value


def _strs(data: Mapping[str, object], key: str) -> tuple[str, ...]:
    values: list[str] = []
    for item in _array(data, key):
        if not isinstance(item, str):
            raise ValueError(f"{key}: expected an array of strings")
        values.append(item)
    return tuple(values)


def _time(data: Mapping[str, object], key: str) -> datetime:
    return parse_time(_str(data, key))


def _optional_time(data: Mapping[str, object], key: str) -> datetime | None:
    value = _optional_str(data, key)
    return None if value is None else parse_time(value)


def _tags(data: Mapping[str, object]) -> tuple[Tag, ...]:
    tags = []
    for item in _array(data, "tags"):
        tag = _object(item, "tags[]")
        tags.append(Tag(name=_str(tag, "name"), value=_str(tag, "value")))
    return tuple(tags)


def parse_send_result(value: object) -> SendResult:
    data = _object(value, "send")
    return SendResult(
        id=_str(data, "id"),
        status=_str(data, "status"),
        subject=_str(data, "subject"),
        created_at=_time(data, "created_at"),
        sent_at=_optional_time(data, "sent_at"),
        error=_optional_str(data, "error"),
        warning=_optional_str(data, "warning"),
    )


def parse_batch(value: object) -> tuple[BatchItem, ...]:
    items: list[BatchItem] = []
    for raw in _array(_object(value, "batch"), "data"):
        item = _object(raw, "data[]")
        index = _int(item, "index")
        error = item.get("error")
        if isinstance(error, dict):
            failure = _object(error, "error")
            items.append(BatchFailed(index, _str(failure, "code"), _str(failure, "message")))
        else:
            items.append(BatchSent(index, parse_send_result(item)))
    return tuple(items)


def _summary(cls: type[_S], data: Mapping[str, object]) -> _S:
    return cls(
        id=_str(data, "id"),
        domain_id=_str(data, "domain_id"),
        api_key_id=_optional_str(data, "api_key_id"),
        key_name=_str(data, "key_name"),
        from_=_str(data, "from"),
        to=_strs(data, "to"),
        cc=_strs(data, "cc"),
        bcc=_strs(data, "bcc"),
        subject=_str(data, "subject"),
        status=_str(data, "status"),
        error=_optional_str(data, "error"),
        created_at=_time(data, "created_at"),
        sent_at=_optional_time(data, "sent_at"),
        scheduled_at=_optional_time(data, "scheduled_at"),
        tags=_tags(data),
        last_event=_optional_str(data, "last_event"),
    )


def parse_send_summary(value: object) -> SendSummary:
    return _summary(SendSummary, _object(value, "send"))


def parse_send(value: object) -> Send:
    data = _object(value, "send")
    events = []
    for raw in _array(data, "events"):
        event = _object(raw, "events[]")
        events.append(
            SendEvent(
                id=_str(event, "id"),
                email_id=_str(event, "email_id"),
                type=_str(event, "type"),
                recipient=_optional_str(event, "recipient"),
                dsn=_optional_str(event, "dsn"),
                detail=_optional_str(event, "detail"),
                occurred_at=_time(event, "occurred_at"),
            )
        )
    deliveries = []
    for raw in _array(data, "deliveries"):
        delivery = _object(raw, "deliveries[]")
        deliveries.append(
            Delivery(
                recipient=_str(delivery, "recipient"),
                status=_str(delivery, "status"),
                dsn=_str(delivery, "dsn"),
                reason=_str(delivery, "reason"),
                reported_at=_time(delivery, "reported_at"),
            )
        )
    return replace(_summary(Send, data), events=tuple(events), deliveries=tuple(deliveries))


def parse_list(value: object) -> ListResult:
    data = _object(value, "page")
    return ListResult(
        sends=tuple(parse_send_summary(item) for item in _array(data, "sends")),
        next_cursor=_optional_str(data, "next_cursor"),
    )


def _received(data: Mapping[str, object]) -> ReceivedEmailData:
    attachments = []
    for raw in _array(data, "attachments"):
        item = _object(raw, "attachments[]")
        attachments.append(
            ReceivedAttachment(
                id=_str(item, "id"),
                filename=_str(item, "filename"),
                content_type=_str(item, "content_type"),
                size_bytes=_int(item, "size_bytes"),
            )
        )
    return ReceivedEmailData(
        email_id=_str(data, "email_id"),
        mailbox=_str(data, "mailbox"),
        recipients=_strs(data, "recipients"),
        from_=_str(data, "from"),
        from_name=_str(data, "from_name"),
        to=_strs(data, "to"),
        cc=_strs(data, "cc"),
        subject=_str(data, "subject"),
        message_id=_optional_str(data, "message_id"),
        text=_str(data, "text"),
        text_truncated=data.get("text_truncated") is True,
        attachments=tuple(attachments),
        received_at=_time(data, "received_at"),
    )


def parse_webhook_event(value: object) -> WebhookEvent | ReceivedWebhookEvent:
    event = _object(value, "event")
    data = _object(event.get("data"), "data")
    if event.get("type") == "email.received":
        return ReceivedWebhookEvent(
            type="email.received",
            created_at=_time(event, "created_at"),
            data=_received(data),
        )
    return WebhookEvent(
        type=_str(event, "type"),
        created_at=_time(event, "created_at"),
        data=WebhookEventData(
            email_id=_str(data, "email_id"),
            from_=_str(data, "from"),
            to=_strs(data, "to"),
            cc=_strs(data, "cc"),
            bcc=_strs(data, "bcc"),
            subject=_str(data, "subject"),
            key_name=_str(data, "key_name"),
            created_at=_time(data, "created_at"),
            tags=_tags(data),
            scheduled_at=_optional_time(data, "scheduled_at"),
            recipient=_optional_str(data, "recipient"),
            dsn=_optional_str(data, "dsn"),
            detail=_optional_str(data, "detail"),
        ),
    )
