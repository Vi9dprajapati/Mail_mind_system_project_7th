import logging

from celery import shared_task
from django.core.cache import cache

from ..models import Email
from . import progress
from .category_manager import sync_master_categories
from .classifier import (
    classify_pending_emails,
    count_eligible,
    eligible_queryset,
)

logger = logging.getLogger(__name__)

BATCH_SIZE = 50
LOCK_TIMEOUT = 3600   # 1 ghanta; har batch ke baad refresh hota hai, crash par apne aap khul jata hai


def _has_new_pending(user_id):
    return Email.objects.filter(
        user_id=user_id,
        classification_status="pending",
        is_manual_category=False,
    ).exists()


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def classify_user_emails_task(self, user_id, include_unclassified=False):
    """
    Ek user ki emails batch-wise classify karta hai.

    include_unclassified=False : sirf nayi (pending) emails      -> automatic / beat
    include_unclassified=True  : pending + unclassified + failed -> page ka "Classify all" button

    Safety:
      - user-level lock (cache) : ek user par ek hi task
      - email-level atomic claim (classifier._claim) : do worker ek email kabhi saath nahi
    """

    lock_key = progress.lock_key(user_id)
    lock_token = self.request.id or "running"

    if not cache.add(lock_key, lock_token, timeout=LOCK_TIMEOUT):
        return {
            "success": True,
            "status": "already_running",
            "user_id": user_id,
        }

    totals = {
        "total": 0,
        "classified": 0,
        "unclassified": 0,
        "failed": 0,
        "user_classified": 0,
    }

    completed = False
    last_id = 0
    use_ai = True
    ai_unavailable = False

    try:
        # Master categories DB me hone chahiye warna rules match hone par bhi save nahi hoga
        sync_master_categories()

        run_total = count_eligible(user_id, include_unclassified)

        progress.set_state(
            user_id,
            status="running",
            mode="all" if include_unclassified else "new",
            total=run_total,
            processed=0,
            classified=0,
            unclassified=0,
            failed=0,
            started_at=progress.now_iso(),
            finished_at=None,
            message="",
            ai_unavailable=False,
            task_id=lock_token,
        )

        while True:

            result = classify_pending_emails(
                user=user_id,
                batch_size=BATCH_SIZE,
                include_unclassified=include_unclassified,
                after_id=last_id,
                use_ai=use_ai,
            )

            processed = result["total"]

            if processed == 0:
                completed = True
                break

            last_id = result["last_id"]

            if result.get("ai_unavailable"):
                use_ai = False
                ai_unavailable = True

            for key in totals:
                totals[key] += result.get(key, 0)

            # Lock refresh + progress update
            cache.set(lock_key, lock_token, timeout=LOCK_TIMEOUT)
            progress.set_state(
                user_id,
                processed=totals["total"],
                total=max(run_total, totals["total"]),
                classified=totals["classified"],
                unclassified=totals["unclassified"],
                failed=totals["failed"],
                ai_unavailable=ai_unavailable,
            )

        progress.set_state(
            user_id,
            status="completed",
            processed=totals["total"],
            total=max(run_total, totals["total"]),
            classified=totals["classified"],
            unclassified=totals["unclassified"],
            failed=totals["failed"],
            finished_at=progress.now_iso(),
            ai_unavailable=ai_unavailable,
        )

        return {
            "success": True,
            "status": "completed",
            "user_id": user_id,
            "results": totals,
        }

    except Exception as exc:
        logger.exception("Classification task failed for user %s", user_id)
        progress.set_state(
            user_id,
            status="failed",
            message=str(exc)[:300],
            finished_at=progress.now_iso(),
        )
        raise

    finally:

        # Release only our own lock.
        if cache.get(lock_key) == lock_token:
            cache.delete(lock_key)

        # Run ke dauran nayi Gmail emails aa gayi? to turant dobara chalao.
        if completed and _has_new_pending(user_id):
            classify_user_emails_task.apply_async(
                args=[user_id, False],
                countdown=5,
            )


@shared_task
def classify_all_users_task(include_unclassified=False):
    """
    Un sabhi users ke liye task queue karta hai jinke paas classify hone wali emails hain.
    Celery beat isse har minute chalata hai -> nayi Gmail emails apne aap classify hoti hain.

    (Purana code sirf 'pending' dekhta tha aur .distinct() Meta ordering ke saath
     duplicate/galat users deta tha; ab order_by() clear karke distinct liya hai.)
    """

    user_ids = (
        eligible_queryset(None, include_unclassified)
        .order_by()
        .values_list("user_id", flat=True)
        .distinct()
    )

    queued = 0
    skipped = 0

    for user_id in user_ids:

        if progress.is_running(user_id) or progress.is_queued(user_id):
            skipped += 1
            continue

        progress.set_state(
            user_id,
            status="queued",
            queued_at=progress.now_iso(),
            mode="all" if include_unclassified else "new",
            processed=0,
            total=0,
            message="",
        )
        classify_user_emails_task.delay(user_id, include_unclassified)
        queued += 1

    return {
        "success": True,
        "status": "queued",
        "users_queued": queued,
        "users_skipped": skipped,
    }
