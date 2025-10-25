from celery import Celery
from kombu import Queue
from opentelemetry.instrumentation.celery import CeleryInstrumentor

from apps.api.config import get_settings

settings = get_settings()

celery_app = Celery(
    "syntheia",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["apps.worker.tasks"],
)

celery_app.conf.task_default_queue = "default"
celery_app.conf.task_queues = (
    Queue("default"),
    Queue("dead"),
)
celery_app.conf.task_routes = {"dead.letter": {"queue": "dead"}}
celery_app.conf.task_default_retry_delay = 5
celery_app.conf.task_time_limit = 300
celery_app.conf.broker_transport_options = {"visibility_timeout": 3600}

CeleryInstrumentor().instrument()
