from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from entropost._models import parse_time


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-11-25T08:41:12Z", datetime(2026, 11, 25, 8, 41, 12, tzinfo=timezone.utc)),
        (
            "2026-11-25T08:41:12.123456789Z",
            datetime(2026, 11, 25, 8, 41, 12, 123456, tzinfo=timezone.utc),
        ),
        (
            "2026-11-25T08:41:12.5+02:00",
            datetime(2026, 11, 25, 8, 41, 12, 500000, tzinfo=timezone(timedelta(hours=2))),
        ),
    ],
)
def test_parse_time(value: str, expected: datetime) -> None:
    assert parse_time(value) == expected


@pytest.mark.parametrize("value", ["2026-11-25", "2026-11-25T08:41:12", "yesterday"])
def test_parse_time_refuses(value: str) -> None:
    with pytest.raises(ValueError, match="RFC 3339"):
        parse_time(value)
