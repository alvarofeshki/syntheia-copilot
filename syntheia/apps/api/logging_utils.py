from __future__ import annotations

import logging
import re

EMAIL_PATTERN = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
PHONE_PATTERN = re.compile(r"\+?\d[\d\-\s]{7,}\d")
MASK_EMAIL = "[redacted-email]"
MASK_PHONE = "[redacted-phone]"
_installed = False


def _mask(text: str) -> str:
    masked = EMAIL_PATTERN.sub(MASK_EMAIL, text)
    masked = PHONE_PATTERN.sub(MASK_PHONE, masked)
    return masked


class PIIFilter(logging.Filter):
    def filter(
        self, record: logging.LogRecord
    ) -> bool:  # pragma: no cover - simple wiring
        if isinstance(record.msg, str):
            record.msg = _mask(record.msg)
        if record.args:
            record.args = tuple(_mask(str(arg)) for arg in record.args)
        return True


def setup_logging_filters() -> None:
    global _installed
    if _installed:
        return
    filter_ = PIIFilter()
    logging.getLogger().addFilter(filter_)
    logging.getLogger("uvicorn").addFilter(filter_)
    logging.getLogger("uvicorn.access").addFilter(filter_)
    _installed = True
