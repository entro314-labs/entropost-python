"""Errors the client raises."""

from __future__ import annotations


class EntropostError(Exception):
    """An error answer from the API, or a 2xx answer that is not the documented shape.

    Attributes:
        status: The HTTP status.
        code: The API's error code (``invalid_request``, ``invalid_json``, ``unauthenticated``,
            ``forbidden``, ``not_found``, ``conflict``, ``payload_too_large``, ``rate_limited``,
            ``internal_error``; the server may add codes), ``unknown_error`` when the answer did
            not carry one, or ``invalid_response`` when a 2xx answer could not be read.
        message: The API's explanation.
        retry_after: The seconds the server asked to wait (``Retry-After``, always sent on a 429),
            or ``None`` when it did not say.
    """

    def __init__(
        self, status: int, code: str, message: str, retry_after: float | None = None
    ) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


class WebhookVerificationError(Exception):
    """A webhook delivery that failed verification: missing headers, a timestamp outside the
    tolerance, no matching signature, or a verified body that is not an event."""
