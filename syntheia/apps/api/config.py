from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_name: str = "syntheia-api"
    environment: str = Field(default="local", alias="ENV")
    database_url: str = Field(
        default="postgresql+psycopg://user:pass@localhost:5432/syntheia",
        alias="DATABASE_URL",
    )
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    api_key: str = Field(default="dev-key", alias="API_KEY")
    webhook_secret: str = Field(default="change-me", alias="WH_SECRET")
    slack_bot_token: str | None = Field(default=None, alias="SLACK_BOT_TOKEN")
    slack_signing_secret: str | None = Field(default=None, alias="SLACK_SIGNING_SECRET")
    conf_threshold: float = Field(default=0.22, alias="CONF_THRESHOLD")
    refund_limit: float = Field(default=1000.0, alias="REFUND_LIMIT")
    otel_endpoint: str | None = Field(default=None, alias="OTEL_EXPORTER_OTLP_ENDPOINT")
    embeddings_model: str = Field(default="text-embedding-3-small")
    chat_model: str = Field(default="gpt-4o-mini")
    rag_top_k: int = 8
    action_whitelist: List[str] = Field(
        default_factory=lambda: ["create_ticket", "refund_preview"]
    )
    pii_mask_fields: List[str] = Field(
        default_factory=lambda: ["email", "phone", "ssn"]
    )

    model_config = {
        "env_file": ".env",
        "extra": "ignore",
        "populate_by_name": True,
    }


@lru_cache
def get_settings() -> Settings:
    return Settings()
