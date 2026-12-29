"""Client for the Entropost transactional email API: send mail, read the send log, verify webhooks.

Example:
    >>> from entropost import Entropost
    >>> with Entropost(os.environ["ENTROPOST_API_KEY"]) as entropost:
    ...     sent = entropost.emails.send({
    ...         "from": "Example <receipts@example.com>",
    ...         "to": "ada@example.org",
    ...         "subject": "Your receipt",
    ...         "text": "Thanks for your order.",
    ...     })
"""

from ._client import (
    DEFAULT_BASE_URL,
    DEFAULT_TIMEOUT,
    AsyncEmails,
    AsyncEntropost,
    Emails,
    Entropost,
)
from ._errors import EntropostError, WebhookVerificationError
from ._models import (
    AddressInput,
    AddressParam,
    AttachmentParam,
    BatchFailed,
    BatchItem,
    BatchSent,
    Delivery,
    DeliveryStatus,
    EventType,
    LastEventFilter,
    ListResult,
    ReceivedAttachment,
    ReceivedEmailData,
    ReceivedWebhookEvent,
    Send,
    SendEvent,
    SendParams,
    SendResult,
    SendStatus,
    SendSummary,
    Tag,
    TagParam,
    WebhookEvent,
    WebhookEventData,
)
from ._webhook import WEBHOOK_TOLERANCE_SECONDS, verify_webhook

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_TIMEOUT",
    "WEBHOOK_TOLERANCE_SECONDS",
    "AddressInput",
    "AddressParam",
    "AsyncEmails",
    "AsyncEntropost",
    "AttachmentParam",
    "BatchFailed",
    "BatchItem",
    "BatchSent",
    "Delivery",
    "DeliveryStatus",
    "Emails",
    "Entropost",
    "EntropostError",
    "EventType",
    "LastEventFilter",
    "ListResult",
    "ReceivedAttachment",
    "ReceivedEmailData",
    "ReceivedWebhookEvent",
    "Send",
    "SendEvent",
    "SendParams",
    "SendResult",
    "SendStatus",
    "SendSummary",
    "Tag",
    "TagParam",
    "WebhookEvent",
    "WebhookEventData",
    "WebhookVerificationError",
    "__version__",
    "verify_webhook",
]
