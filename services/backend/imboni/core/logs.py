"""One line of JSON for each log entry, so a log service can search them.

Logs leave the machine. Keys, passwords and the contents of database rows are taken out here,
whatever the code that wrote the entry did."""

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

# The request that is being answered, so that every entry about it can be found.
reference: ContextVar[str] = ContextVar("reference", default="")

_SECRETS = (
    (re.compile(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{8,}"), r"\1 [hidden]"),
    (re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]*"), "[hidden token]"),
    (re.compile(r"(\w+://[^\s:/@]+:)[^\s@]+@"), r"\1[hidden]@"),
    (
        re.compile(r"\b(sk|sb_secret|FLWSECK|FLWSECK_TEST|xox[a-z]|AIza)[-_]?[\w-]{8,}"),
        "[hidden key]",
    ),
    (
        re.compile(
            r"(?i)([\"']?(?:api[_-]?key|secret|password|token|authorization)[\"']?\s*[:=]\s*)"
            r"[\"']?[^\s\"',}&]{4,}"
        ),
        r"\1[hidden]",
    ),
    # PostgreSQL repeats the row here, which can be anything that a company wrote.
    (re.compile(r"(?m)(DETAIL|CONTEXT):.*$"), r"\1: [left out]"),
)


def clean(text: str) -> str:
    for pattern, instead in _SECRETS:
        text = pattern.sub(instead, text)
    return text


class _Json(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "service": self._service,
            "message": clean(record.getMessage()),
        }
        if found := reference.get():
            entry["reference"] = found
        entry |= getattr(record, "fields", {})
        if record.exc_info:
            entry["error"] = clean(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False)


class _Plain(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return clean(super().format(record))


def set_up(service: str) -> None:
    """Call once, when a process starts."""
    handler = logging.StreamHandler(sys.stderr)
    # A person at a terminal reads plain lines more easily.
    handler.setFormatter(
        _Plain("%(asctime)s %(levelname)s %(message)s") if sys.stderr.isatty() else _Json(service)
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    # Our own entry for each request says more, without what stands in the address.
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("httpx").setLevel(logging.WARNING)
