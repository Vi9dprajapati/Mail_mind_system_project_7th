
from celery import shared_task
from django.contrib.auth.models import User

from .models import GmailSyncState
from .views import initial_gmail_sync, incremental_gmail_sync

from .classification.tasks import classify_user_emails_task


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 5},
)
def start_gmail_sync(self, user_id):

    user = User.objects.get(id=user_id)

    sync_state, _ = GmailSyncState.objects.get_or_create(
        user=user
    )

    if not sync_state.initial_sync_completed:
        result = initial_gmail_sync(user)
    else:
        result = incremental_gmail_sync(user)

    # Start classification only after successful Gmail sync.
    classify_user_emails_task.delay(user.id)

    return result
