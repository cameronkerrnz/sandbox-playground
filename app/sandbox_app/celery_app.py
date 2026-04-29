from celery import Celery
from config import Config

celery = Celery('sandbox_app')
celery.config_from_object({
    'broker_url': Config.CELERY_BROKER_URL,
    'result_backend': Config.CELERY_RESULT_BACKEND,
    'task_serializer': 'json',
    'result_serializer': 'json',
    'accept_content': ['json'],
    'task_default_queue': 'sandbox_jobs',
    'task_track_started': True,
    'worker_prefetch_multiplier': 1,
})

# Import tasks so they are registered
import sandbox_app.tasks.sandbox_task  # noqa: F401, E402
