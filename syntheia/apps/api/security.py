from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from fastapi import Header, HTTPException, status

from .config import get_settings

settings = get_settings()


def mask_pii(payload: dict[str, Any]) -> dict[str, Any]:
    redacted = {}
    for key, value in payload.items():
        if isinstance(value, dict):
            redacted[key] = mask_pii(value)
        elif isinstance(value, list):
            redacted[key] = [
                mask_pii(item) if isinstance(item, dict) else item for item in value
            ]
        elif key.lower() in settings.pii_mask_fields:
            redacted[key] = "***"
        else:
            redacted[key] = value
    return redacted


def hash_payload(payload: dict[str, Any]) -> str:
    normalized = json.dumps(payload, sort_keys=True).encode()
    return hashlib.sha256(normalized).hexdigest()


def verify_hmac(signature: str | None, body: bytes) -> None:
    if not signature:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing signature"
        )

    computed = hmac.new(
        settings.webhook_secret.encode(), body, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(computed, signature):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature"
        )


def api_key_guard(x_api_key: str = Header(default="", alias="X-API-Key")) -> None:
    if x_api_key != settings.api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key"
        )


def slack_signature_guard(
    timestamp: str = Header(alias="X-Slack-Request-Timestamp"),
    signature: str = Header(alias="X-Slack-Signature"),
) -> tuple[str, str]:
    return timestamp, signature


def verify_slack_signature(timestamp: str, signature: str, body: bytes) -> None:
    secret = settings.slack_signing_secret
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Slack secret not configured",
        )
    base = f"v0:{timestamp}:{body.decode()}".encode()
    expected = "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Slack signature"
        )
