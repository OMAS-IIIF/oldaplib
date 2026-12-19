"""Request-local correlation and bounded timing records for the Jena transport."""

from contextvars import ContextVar
import logging
import os
import re
from time import monotonic
from uuid import uuid4

request_id: ContextVar[str | None] = ContextVar('oldap_jena_request_id', default=None)
_logger = logging.getLogger(__name__)


def enabled() -> bool:
    """Include successful calls only during an explicit diagnostic session."""
    return os.getenv('OLDAP_JENA_DIAGNOSTICS') == '1'


if enabled():
    _logger.setLevel(logging.INFO)
    if not _logger.hasHandlers():
        _logger.addHandler(logging.StreamHandler())
        _logger.propagate = False


def current_id() -> str:
    """Use the API's opaque ID or generate a fresh one for a standalone call."""
    value = request_id.get()
    return value if value and re.fullmatch('[a-f0-9]{32}', value) else uuid4().hex


def record(identifier: str, operation: str, started: float, status: int, outcome: str) -> None:
    """Never serialize requests, exception text, response bodies or session IDs."""
    failed = status == 0 or status >= 500
    if failed or enabled():
        _logger.log(logging.WARNING if failed else logging.INFO,
                    'jena_transport request_id=%s operation=%s status=%d outcome=%s elapsed_ms=%.3f',
                    identifier, operation, status, outcome, (monotonic() - started) * 1000)
