"""The TMDB API key must not reach the HTTP client's request log lines."""

import subprocess
import sys

# A fresh interpreter, as in a Celery worker: nothing has imported the feed code.
_SCRIPT = """
import asyncio, logging, sys
import httpx2 as httpx
import jidou.services.tmdb

logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(message)s")

async def main():
    transport = httpx.MockTransport(lambda r: httpx.Response(200, request=r))
    async with httpx.AsyncClient(transport=transport) as client:
        await client.get("https://api.themoviedb.org/3/tv/1", params={"api_key": "FAKEKEY123"})

asyncio.run(main())
"""


def test_importing_the_tmdb_service_redacts_request_logs() -> None:
    run = subprocess.run(
        [sys.executable, "-c", _SCRIPT], capture_output=True, text=True, check=True
    )

    assert "api.themoviedb.org/3/tv/1" in run.stdout
    assert "FAKEKEY123" not in run.stdout + run.stderr
