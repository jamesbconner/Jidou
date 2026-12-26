"""Make untrusted text safe to write into a plain-text log line."""


def one_line(value: str) -> str:
    """Escape line breaks so *value* cannot start a new log line.

    CodeQL's ``py/log-injection`` query recognises ``str.replace`` on newlines
    as a sanitizer, which is why this does not use ``%r`` or a regex.

    Args:
        value: Text that came from a request or another untrusted source.

    Returns:
        *value* with carriage returns and newlines written as ``\\r`` and ``\\n``.
    """
    return value.replace("\r", "\\r").replace("\n", "\\n")
