# Entropost Python SDK

A client for the Entropost transactional email API: send mail, read the send log, verify webhook
deliveries. Python 3.10 or newer; one dependency, [httpx](https://www.python-httpx.org/).

```sh
pip install entropost
```

## Send

```python
import os
from datetime import datetime, timedelta, timezone

from entropost import Entropost, EntropostError

with Entropost(os.environ["ENTROPOST_API_KEY"]) as entropost:  # eptx_…
    # Options: base_url="https://api.entropost.com", http_client=httpx.Client(...)
    try:
        sent = entropost.emails.send(
            {
                "from": "Example <receipts@example.com>",
                "to": ["Ada <ada@example.org>", {"email": "grace@example.org", "name": "Grace"}],
                "subject": "Your receipt",
                "text": "Thanks for your order.",
                "html": "<p>Thanks for your order.</p>",
                "attachments": [
                    {
                        "filename": "receipt.pdf",
                        "content": pdf_bytes,
                        "content_type": "application/pdf",
                    },
                ],
                "tags": [{"name": "category", "value": "receipt"}],
            },
            idempotency_key=f"receipt-{order_id}",
        )
    except EntropostError as err:
        if err.status == 429:
            ...  # err.retry_after: seconds until the key's budget frees
        raise
    if sent.warning:
        # HTTP 202: accepted, but not confirmed as sent. Do not send again.
        print(f"send {sent.id} is {sent.status}: {sent.warning}")
```

An attachment's `content` is bytes, or a string that is already base64.

### Schedule and cancel

```python
later = entropost.emails.send(
    {
        "from": "receipts@example.com",
        "to": "ada@example.org",
        "subject": "Reminder",
        "text": "Your trial ends tomorrow.",
        "scheduled_at": datetime.now(timezone.utc) + timedelta(days=1),  # timezone-aware
    }
)
assert later.status == "scheduled"
entropost.emails.cancel(later.id)  # EntropostError with status 409 once it is no longer scheduled
```

### Batch

```python
from entropost import BatchFailed

results = entropost.emails.batch(
    [receipt_for(order) for order in orders], idempotency_key="import-77"
)
for item in results:
    if isinstance(item, BatchFailed):
        print(item.index, item.code, item.message)
    else:
        print(item.index, item.email.id, item.email.status)
```

1 to 100 emails. Every email is checked before any is sent, and the whole batch must fit the key's
budget; then each is answered on its own.

## Read sends (full-access keys)

```python
send = entropost.emails.get(sent.id)  # with .events and .deliveries

page = entropost.emails.list(last_event="email.bounced", tag="category:receipt", limit=100)
page.sends, page.next_cursor

for send in entropost.emails.iterate(q="ada@example.org"):  # follows next_cursor
    print(send.id, send.last_event)
```

## Async

`AsyncEntropost` has the same methods, awaited, over an `httpx.AsyncClient`:

```python
from entropost import AsyncEntropost

async with AsyncEntropost(os.environ["ENTROPOST_API_KEY"]) as entropost:
    sent = await entropost.emails.send({...})
    async for send in entropost.emails.iterate(last_event="email.bounced"):
        ...
```

## Webhooks

Pass the raw body, not re-serialized JSON:

```python
from entropost import ReceivedWebhookEvent, WebhookVerificationError, verify_webhook

try:
    event = verify_webhook(request.body, request.headers, os.environ["ENTROPOST_WEBHOOK_SECRET"])
except WebhookVerificationError:
    return Response(status_code=400)
if isinstance(event, ReceivedWebhookEvent):  # "email.received": mail that reached your mailbox
    file_letter(event.data.recipients, event.data.from_, event.data.text)
elif event.type == "email.bounced":
    mark_bounced(event.data.recipient)
```

`webhook-id` is the same on every retry, so a receiver can drop repeats.

## Errors

Every error answer raises `EntropostError` with `status`, `code` (`invalid_request`,
`unauthenticated`, `forbidden`, `not_found`, `conflict`, `rate_limited`, …), `message` and
`retry_after` (seconds, from `Retry-After`; always set on a 429). Network failures raise httpx's
own exceptions. The client does not retry.

The full API contract is in the Entropost repository at `docs/TRANSACTIONAL_API.md`.
