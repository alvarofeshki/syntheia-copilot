from __future__ import annotations

from contextlib import suppress

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Gauge, Histogram

from .config import get_settings

settings = get_settings()

REQUEST_COUNTER = Counter(
    "syntheia_http_requests_total",
    "Total HTTP requests",
    labelnames=("route", "method", "status"),
)
REQUEST_LATENCY = Histogram(
    "syntheia_http_request_latency_seconds",
    "Latency of HTTP requests",
    labelnames=("route", "method"),
)
TASK_COUNTER = Counter(
    "syntheia_celery_tasks_total",
    "Total Celery tasks",
    labelnames=("task", "state"),
)
DLQ_SIZE = Gauge(
    "syntheia_dlq_size",
    "Current DLQ size",
)


def setup_tracing(app) -> None:
    if not settings.otel_endpoint:
        return

    resource = Resource.create(
        {
            "service.name": settings.app_name,
            "deployment.environment": settings.environment,
        }
    )
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=settings.otel_endpoint, insecure=True)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    with suppress(Exception):
        FastAPIInstrumentor.instrument_app(app)
