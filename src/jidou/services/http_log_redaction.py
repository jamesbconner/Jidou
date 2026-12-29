"""Keep credentials in request URLs out of the HTTP client's log lines.

``httpx2`` logs every request at INFO with its full URL, so any service that
sends a secret in a URL calls :func:`install_http_log_redaction`.
"""

import contextvars
import logging
import re
from urllib.parse import urlsplit

# Set while a feed request is in flight so the HTTP client's own log lines can
# be scrubbed down to scheme://host (see RedactUrlsFilter).
in_feed_fetch: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "jidouin_feed_fetch", default=False
)

_URL_TOKEN = re.compile(r"https?://[^\s\"']+")


def redact_url(url: str) -> str:
    """Return only ``scheme://host[:port]`` of *url*, for logs and labels.

    Path and query are both dropped: trackers embed the passkey in either
    (``/rss/<passkey>``, ``?passkey=...``), and userinfo may carry credentials.

    Args:
        url: A feed URL that may embed credentials.

    Returns:
        ``scheme://host[:port]``, or ``"<invalid url>"`` if it cannot be parsed.
    """
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if ":" in host:  # IPv6 literal
            host = f"[{host}]"
        port = parts.port
    except ValueError:
        return "<invalid url>"
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


class RedactUrlsFilter(logging.Filter):
    """Scrub URLs in log lines emitted by the HTTP client.

    ``httpx2`` logs every request at INFO as ``HTTP Request: GET <full url>``.
    Always: userinfo and query strings are removed. While a feed fetch is in
    flight (``in_feed_fetch``), the path is dropped too, because feed URLs may
    carry the passkey there. Other callers (e.g. TMDB, whose ``api_key`` rides
    in the query string) keep their paths for debugging.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        drop_path = in_feed_fetch.get()

        def _scrub(match: re.Match[str]) -> str:
            url = match.group(0)
            if drop_path:
                return redact_url(url)
            try:
                parts = urlsplit(url)
            except ValueError:
                return "<invalid url>"
            return redact_url(url) + parts.path

        record.msg = _URL_TOKEN.sub(_scrub, record.getMessage())
        record.args = None
        return True


def install_http_log_redaction() -> None:
    """Add the redaction filter to the HTTP client's logger, once."""
    http_logger = logging.getLogger("httpx2")
    if not any(isinstance(f, RedactUrlsFilter) for f in http_logger.filters):
        http_logger.addFilter(RedactUrlsFilter())
