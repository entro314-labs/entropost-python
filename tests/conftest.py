from __future__ import annotations

from collections.abc import Iterator

import pytest
import respx
from payloads import BASE_URL


@pytest.fixture
def api() -> Iterator[respx.MockRouter]:
    with respx.mock(base_url=BASE_URL, assert_all_called=True) as router:
        yield router


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
