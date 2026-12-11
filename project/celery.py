
import os

from celery import Celery
from celery.signals import worker_ready

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project.settings")

app = Celery("project")

app.config_from_object(
    "django.conf:settings",
    namespace="CELERY"
)

app.autodiscover_tasks()

app.conf.imports = (
    "emails.tasks",
    "emails.classification.tasks",
)


@worker_ready.connect
def start_classification_on_worker_start(sender, **kwargs):
    app.send_task(
        "emails.classification.tasks.classify_all_users_task"
    )
