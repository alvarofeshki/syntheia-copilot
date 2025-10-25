from __future__ import annotations

import logging
from typing import Any

import httpx

from .config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


class SlackNotifier:
    def __init__(self, token: str | None) -> None:
        self._token = token

    async def post_message(self, channel: str, text: str) -> None:
        if not self._token:
            logger.warning("Slack token not configured; skipping post")
            return
        url = "https://slack.com/api/chat.postMessage"
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json; charset=utf-8",
        }
        payload: dict[str, Any] = {"channel": channel, "text": text}
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(url, headers=headers, json=payload)
            data = response.json()
            if not data.get("ok"):
                logger.error("Slack post failed", extra={"response": data})


slack_client = SlackNotifier(settings.slack_bot_token)
