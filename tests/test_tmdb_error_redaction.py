"""A failed TMDB request must not carry the API key into logs or responses."""

import traceback
from unittest.mock import patch

import httpx2 as httpx
import pytest

from jidou.services.tmdb import TMDBService

# A name, not a literal at the call site: tracebacks quote source lines.
_KEY = "FAKEKEY123"


@pytest.mark.parametrize("status", [401, 404, 429, 500])
async def test_status_error_does_not_carry_the_api_key(status: int) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(status, request=request))
    client = httpx.AsyncClient

    with (
        patch(
            "jidou.services.tmdb.httpx.AsyncClient",
            lambda **kw: client(transport=transport, **kw),
        ),
        pytest.raises(httpx.HTTPStatusError) as caught,
    ):
        await TMDBService(api_key=_KEY)._get_with_retry(
            "https://api.themoviedb.org/3/tv/1", {"api_key": _KEY}, "/tv/1"
        )

    assert _KEY not in "".join(traceback.format_exception(caught.value))
    assert caught.value.response.status_code == status
    assert "/tv/1" in str(caught.value)
