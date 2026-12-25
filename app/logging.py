"""One redaction filter for every log line, including exceptions and httpx."""
from __future__ import annotations

import logging
import re

PATTERNS = [
    (re.compile(r"(?i)bearer\s+\S+"), "Bearer [key]"),
    (re.compile(r"\bgsk_\w+"), "[key]"),
    (re.compile(r"postgres(?:ql)?(?:\+\w+)?://\S+"), "[database-url]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"(?<!\w)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\w)"), "[phone]"),
    (re.compile(r"(?<!\w)[1-9]\d{2}\s?\d{3}(?!\w)"), "[pincode]"),
]


def redact(value: str) -> str:
    for pattern, token in PATTERNS:
        value = pattern.sub(token, value)
    return value


class RedactingFormatter(logging.Formatter):
    """Redacts the finished line, so tracebacks are covered too."""

    def formatException(self, ei) -> str:  # noqa: N802
        # Exception text can quote database parameters or request bodies. Keep the type and location only.
        lines, tb = [], ei[2]
        while tb is not None:
            code = tb.tb_frame.f_code
            lines.append(f"  {code.co_filename}:{tb.tb_lineno} in {code.co_name}")
            tb = tb.tb_next
        return "\n".join([*lines[-8:], f"  {ei[0].__name__ if ei[0] else 'Exception'}"])

    def format(self, record: logging.LogRecord) -> str:
        # Times are removed from redaction so timestamps stay readable.
        record.message = redact(record.getMessage())
        out = f"{self.formatTime(record)} {record.levelname} {record.name} {record.message}"
        if record.exc_info:
            out += "\n" + redact(self.formatException(record.exc_info))
        return out


def setup_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    # Access lines contain chat tokens and httpx lines contain AWBs; our own client logs path templates.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
