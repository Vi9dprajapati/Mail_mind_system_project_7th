import logging
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .normalizer import normalize_email
from .rules import classify_rules
from .category_manager import get_category_objects
from .ollama_classifier import (
    OllamaUnavailable,
    classify_with_ollama,
    ollama_enabled,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------
# Kaun si emails process hongi
#
# ROOT CAUSE of "total: 0":  purana code sirf classification_status="pending"
# select karta tha, jabki aapki 2,729 emails "unclassified" hain.
# ---------------------------------------------------------------------
PENDING_ONLY = ("pending",)                              # nayi emails (automatic)
RETRY_STATUSES = ("pending", "unclassified", "failed")   # "Classify all" button
STALE_PROCESSING_MINUTES = 15                            # worker crash ho gaya to "processing" wapas eligible


def eligible_queryset(user=None, include_unclassified=False, after_id=0):
    """
    Wo emails jinhe classify karna hai.
    - manual category wali emails kabhi nahi
    - classified / user_classified kabhi dobara nahi
    - 'processing' tabhi jab 15+ minute se atki ho (crashed worker)
    """
    from ..models import Email

    statuses = RETRY_STATUSES if include_unclassified else PENDING_ONLY
    stale = timezone.now() - timedelta(minutes=STALE_PROCESSING_MINUTES)

    queryset = Email.objects.filter(
        is_manual_category=False,
        id__gt=after_id,
    ).filter(
        Q(classification_status__in=statuses)
        | Q(classification_status="processing", updated_at__lt=stale)
    )

    if user is not None:
        queryset = queryset.filter(user_id=user)

    return queryset


def count_eligible(user=None, include_unclassified=False):
    return eligible_queryset(user, include_unclassified).count()


def classify_email_data(email_data):
    """
    Rule-only classification.
    This function does not call Ollama or Groq.
    """

    normalized_email = normalize_email(email_data)

    return classify_rules(normalized_email)


# ---------------------------------------------------------------------
# Rules  ->  Ollama (optional)  ->  Gmail-label / sender heuristics  ->  Others
# ---------------------------------------------------------------------

def _fallback_to_others_enabled():
    return bool(getattr(settings, "MAILMIND_FALLBACK_TO_OTHERS", True))


def _heuristic_classification(normalized):
    """Rules aur AI dono fail hon to Gmail tabs / sender se andaza."""
    labels = set(normalized.get("gmail_labels") or [])
    sender = (normalized.get("sender_email") or "").lower()

    if "category_promotions" in labels:
        return "Promotions & Offers", "Promotional Emails", "Gmail Promotions tab."
    if "category_social" in labels or "category_forums" in labels:
        return "Social Media", "Community Updates", "Gmail Social/Forums tab."
    if "category_updates" in labels:
        return "Others", "Service Notifications", "Gmail Updates tab."

    if any(part in sender for part in (
        "noreply", "no-reply", "donotreply", "do-not-reply",
        "notification", "notifications@", "alerts@", "mailer-daemon",
    )):
        return "Others", "Service Notifications", "Automated no-reply sender."

    if any(part in sender for part in ("newsletter", "news@", "digest@", "marketing@")):
        return "Promotions & Offers", "Newsletters", "Newsletter sender."

    return None


def _decide(normalized, use_ai=True):
    """
    Returns (result_dict, ai_unavailable).
    result_dict me hamesha is_important / is_urgent rules se aate hain.
    """
    result = classify_rules(normalized)
    ai_unavailable = False

    if result["matched"]:
        return result, ai_unavailable

    # 1) Local Ollama
    if use_ai and ollama_enabled():
        try:
            ai = classify_with_ollama(normalized)
        except OllamaUnavailable as exc:
            logger.warning("Ollama unavailable, skipping AI for this run: %s", exc)
            ai = None
            ai_unavailable = True
        except Exception:
            logger.exception("Ollama classification error")
            ai = None

        if ai:
            result = {
                **result,
                "matched": True,
                "category": ai["category"],
                "subcategory": ai["subcategory"],
                "confidence": ai["confidence"],
                "reason": ai["reason"],
                "method": "ollama",
            }
            return result, ai_unavailable

    # 2) Gmail labels / sender heuristics
    heuristic = _heuristic_classification(normalized)
    if heuristic:
        result = {
            **result,
            "matched": True,
            "category": heuristic[0],
            "subcategory": heuristic[1],
            "confidence": 0.5,
            "reason": heuristic[2],
            "method": "heuristic",
        }
        return result, ai_unavailable

    # 3) Aakhri fallback: Others / Other Emails (taaki unclassified 0 ho sake)
    if _fallback_to_others_enabled():
        result = {
            **result,
            "matched": True,
            "category": "Others",
            "subcategory": "Other Emails",
            "confidence": 0.3,
            "reason": "No rule or AI match; placed in Others.",
            "method": "fallback",
        }

    return result, ai_unavailable


def _claim(email_id, include_unclassified, force=False):
    """
    Email ko atomically 'processing' mark karta hai.
    Sirf EK worker ko 1 milta hai; baaki ko 0 -> wo email skip kar dete hain.
    (Do workers ek hi email ko kabhi saath classify nahi karenge.)
    """
    from ..models import Email

    statuses = RETRY_STATUSES if include_unclassified else PENDING_ONLY
    now = timezone.now()
    stale = now - timedelta(minutes=STALE_PROCESSING_MINUTES)

    condition = Q(classification_status="processing", updated_at__lt=stale)
    if force:
        condition |= ~Q(classification_status="processing")
    else:
        condition |= Q(classification_status__in=statuses)

    return Email.objects.filter(
        condition,
        id=email_id,
        is_manual_category=False,
    ).update(classification_status="processing", updated_at=now)


def classify_email_instance(email_id, force=False, use_ai=True, include_unclassified=True):
    """
    Ek existing Django Email record classify karta hai.

    - Manual category kabhi overwrite nahi hoti.
    - Already classified emails skip (force=True se dobara).
    - Important / Urgent MailMind ke independent flags hain; legacy is_important kabhi nahi badalta.
    """

    from ..models import Email

    try:
        email = Email.objects.get(id=email_id)
    except Email.DoesNotExist:
        return {"success": False, "status": "failed", "error": "Email not found."}

    # Never overwrite a user-assigned category.
    if email.is_manual_category:
        Email.objects.filter(id=email.id).update(
            classification_status="user_classified",
            updated_at=timezone.now(),
        )
        return {
            "success": True,
            "status": "user_classified",
            "message": "Manual category preserved.",
        }

    if not _claim(email.id, include_unclassified, force=force):
        return {
            "success": True,
            "status": "skipped",
            "message": "Already classified or being processed by another worker.",
        }

    try:
        normalized = normalize_email(email)
        result, ai_unavailable = _decide(normalized, use_ai=use_ai)

        category = subcategory = None
        if result["matched"]:
            category, subcategory = get_category_objects(
                result["category"],
                result["subcategory"],
            )
            if category is None:
                logger.warning(
                    "Category missing in DB: %s / %s",
                    result["category"], result["subcategory"],
                )

        status = "classified" if category is not None else "unclassified"

        Email.objects.filter(id=email.id).update(
            category=category,
            subcategory=subcategory,
            classification_status=status,
            ai_is_important=result["is_important"],
            is_urgent=result["is_urgent"],
            updated_at=timezone.now(),
        )

        return {
            "success": True,
            "status": status,
            "category": category.name if category else None,
            "subcategory": subcategory.name if subcategory else None,
            "confidence": result.get("confidence", 0.0),
            "method": result.get("method"),
            "reason": result.get("reason"),
            "ai_is_important": result["is_important"],
            "is_urgent": result["is_urgent"],
            "ai_unavailable": ai_unavailable,
        }

    except Exception as exc:
        logger.exception("Classification failed for email %s", email_id)

        Email.objects.filter(id=email_id).update(
            classification_status="failed",
            updated_at=timezone.now(),
        )

        return {
            "success": False,
            "status": "failed",
            "error": str(exc),
        }


def classify_pending_emails(
    user=None,
    batch_size=100,
    include_unclassified=False,
    after_id=0,
    use_ai=True,
):
    """
    Emails ko batch me classify karta hai.

    - include_unclassified=False : sirf nayi (pending) emails
    - include_unclassified=True  : pending + unclassified + failed
    - after_id : keyset cursor; ek run me har email sirf ek baar try hoti hai
                 (jo unclassified reh jaye wo infinite loop nahi banati)
    - Manual / already classified emails kabhi process nahi hoti.
    """

    queryset = eligible_queryset(user, include_unclassified, after_id)

    email_ids = list(
        queryset.order_by("id").values_list("id", flat=True)[:batch_size]
    )

    results = {
        "total": len(email_ids),
        "classified": 0,
        "unclassified": 0,
        "failed": 0,
        "user_classified": 0,
        "skipped": 0,
        "last_id": after_id,
        "ai_unavailable": False,
    }

    ai_on = use_ai

    for email_id in email_ids:
        result = classify_email_instance(
            email_id,
            use_ai=ai_on,
            include_unclassified=include_unclassified,
        )

        if result.get("ai_unavailable"):
            ai_on = False                  # Ollama band hai: is run me baar-baar timeout na ho
            results["ai_unavailable"] = True

        status = result.get("status")
        if status in results:
            results[status] += 1

        results["last_id"] = email_id

    return results