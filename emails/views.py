
import os
import base64
from datetime import datetime, timezone as dt_timezone
from email.utils import parsedate_to_datetime
from django.conf import settings
from django.shortcuts import render, redirect
from django.contrib.auth.models import User
# COMMIT: EMAIL VIEWER API
from django.http import HttpResponse, JsonResponse
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.errors import HttpError

from .models import (
    Email,
    EmailCategory,
    EmailSubCategory,
    GoogleToken,
    GmailSyncState,
)


# ==========================================
# LOCAL DEVELOPMENT SECURITY
# ==========================================

# Only for local HTTP development.
# Production must use HTTPS.
if settings.DEBUG:
    os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"


# ==========================================
# GOOGLE OAUTH SCOPES
# ==========================================

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
]


# ==========================================
# LANDING PAGE
# ==========================================

def landing_page(request):
    return render(request, "emails/landing.html")


# ==========================================
# GOOGLE LOGIN
# ==========================================

def google_login(request):

    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [
                    settings.GOOGLE_REDIRECT_URI
                ],
            }
        },
        scopes=SCOPES,
        redirect_uri=settings.GOOGLE_REDIRECT_URI,
        autogenerate_code_verifier=True,
    )

    authorization_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )

    request.session["google_oauth_state"] = state
    request.session["google_code_verifier"] = flow.code_verifier

    return redirect(authorization_url)


# ==========================================
# GOOGLE CREDENTIALS
# ==========================================

def get_google_credentials(user):

    try:
        token_data = GoogleToken.objects.get(user=user)

    except GoogleToken.DoesNotExist:
        return None

    credentials = Credentials(
        token=token_data.access_token or None,
        refresh_token=token_data.refresh_token or None,
        token_uri=token_data.token_uri,
        client_id=token_data.client_id,
        client_secret=token_data.client_secret,
        scopes=(
            token_data.scopes.split()
            if token_data.scopes
            else SCOPES
        ),
    )

    # Refresh expired access token
    if credentials.expired and credentials.refresh_token:

        credentials.refresh(Request())

        token_data.access_token = credentials.token or ""
        token_data.expiry = credentials.expiry

        token_data.save(
            update_fields=[
                "access_token",
                "expiry",
                "updated_at",
            ]
        )

    if not credentials.valid:
        return None

    return credentials


# ==========================================
# EMAIL BODY EXTRACTION
# ==========================================

def decode_email_body(payload):
    """
    COMMIT: HTML + TEXT EMAIL BODY EXTRACTION
    Gmail multipart messages may contain text/plain, text/html, or both.
    Prefer HTML for faithful email layout; fall back to plain text.
    """
    html_bodies = []
    plain_bodies = []

    def decode_part_data(data):
        if not data:
            return ""

        try:
            decoded_bytes = base64.urlsafe_b64decode(
                data + "=" * (-len(data) % 4)
            )
            return decoded_bytes.decode("utf-8", errors="replace")
        except Exception as error:
            print("EMAIL BODY DECODE ERROR:", str(error))
            return ""

    def walk_parts(part):
        mime_type = (part.get("mimeType") or "").lower()
        body = part.get("body") or {}
        data = body.get("data")

        if data:
            decoded = decode_part_data(data)

            if decoded:
                if mime_type == "text/html":
                    html_bodies.append(decoded)
                elif mime_type == "text/plain":
                    plain_bodies.append(decoded)

        for child in part.get("parts", []) or []:
            walk_parts(child)

    walk_parts(payload or {})

    # HTML preserves the original email layout, tables, links and formatting.
    if html_bodies:
        return "\n".join(html_bodies)

    if plain_bodies:
        return "\n\n".join(plain_bodies)

    # Fallback for simple, non-multipart messages.
    root_body = (payload or {}).get("body") or {}
    fallback = decode_part_data(root_body.get("data"))
    return fallback or ""

# ==========================================
# EMAIL HEADER EXTRACTION
# ==========================================

def get_header(headers, header_name):

    for header in headers:

        if header.get("name", "").lower() == header_name.lower():
            return header.get("value", "")

    return ""


# ==========================================
# SAVE GMAIL MESSAGE
# ==========================================

def save_gmail_message(user, message):

    payload = message.get("payload", {})
    headers = payload.get("headers", [])

    gmail_labels = message.get("labelIds", [])

    sender = get_header(headers, "From")
    receiver = get_header(headers, "To")
    cc = get_header(headers, "Cc")
    subject = get_header(headers, "Subject")

    body_text = decode_email_body(payload)

    internal_date = message.get("internalDate")

    received_at = None

    if internal_date:

        received_at = datetime.fromtimestamp(
            int(internal_date) / 1000,
            tz=dt_timezone.utc
        )

    if not received_at:

        date_header = get_header(headers, "Date")

        try:
            received_at = parsedate_to_datetime(date_header)

        except Exception:
            received_at = timezone.now()

    defaults = {
        "thread_id": message.get("threadId", ""),
        "gmail_labels": gmail_labels,
        "sender": sender,
        "receiver": receiver,
        "cc": cc,
        "subject": subject,
        "snippet": message.get("snippet", ""),
        "body_text": body_text,
        "received_at": received_at,
        "is_read": "UNREAD" not in gmail_labels,
        "is_starred": "STARRED" in gmail_labels,
        "is_important": "IMPORTANT" in gmail_labels,
    }

    email_obj, created = Email.objects.update_or_create(
        user=user,
        gmail_message_id=message["id"],
        defaults=defaults,
    )

    return email_obj, created


# ==========================================
# INITIAL GMAIL SYNC
# ==========================================

def initial_gmail_sync(user):

    credentials = get_google_credentials(user)

    if not credentials:
        raise Exception(
            "Google credentials invalid. Please login again."
        )

    service = build(
        "gmail",
        "v1",
        credentials=credentials,
        cache_discovery=False,
    )

    sync_state, _ = GmailSyncState.objects.get_or_create(
        user=user
    )

    if sync_state.initial_sync_completed:

        return {
            "status": "already_completed",
            "synced": sync_state.synced_messages,
        }

    sync_state.sync_status = "running"
    sync_state.save()

    page_token = sync_state.next_page_token

    try:

        while True:

            response = service.users().messages().list(
                userId="me",
                maxResults=100,
                pageToken=page_token,
                includeSpamTrash=True,
            ).execute()

            messages = response.get("messages", [])

            for item in messages:

                message = service.users().messages().get(
                    userId="me",
                    id=item["id"],
                    format="full",
                ).execute()

                with transaction.atomic():

                    _, created = save_gmail_message(
                        user,
                        message
                    )

                    # Count only newly inserted emails
                    if created:
                        sync_state.synced_messages += 1

                # Save progress periodically
                sync_state.save(
                    update_fields=[
                        "synced_messages",
                        "updated_at",
                    ]
                )

            page_token = response.get("nextPageToken")

            sync_state.next_page_token = page_token

            sync_state.save(
                update_fields=[
                    "next_page_token",
                    "updated_at",
                ]
            )

            if not page_token:
                break

        # Get latest Gmail history ID after initial sync
        profile = service.users().getProfile(
            userId="me"
        ).execute()

        sync_state.history_id = str(
            profile.get("historyId", "")
        )

        sync_state.initial_sync_completed = True
        sync_state.sync_status = "completed"
        sync_state.next_page_token = None

        sync_state.total_messages = sync_state.synced_messages
        sync_state.last_synced_at = timezone.now()

        sync_state.save()

        return {
            "status": "completed",
            "synced": sync_state.synced_messages,
        }

    except Exception:

        sync_state.sync_status = "failed"

        sync_state.save(
            update_fields=[
                "sync_status",
                "updated_at",
            ]
        )

        raise


# ==========================================
# INCREMENTAL GMAIL SYNC
# ==========================================

def incremental_gmail_sync(user):

    sync_state = GmailSyncState.objects.get(user=user)

    if not sync_state.initial_sync_completed:
        return initial_gmail_sync(user)

    credentials = get_google_credentials(user)

    if not credentials:
        raise Exception("Google credentials invalid.")

    service = build(
        "gmail",
        "v1",
        credentials=credentials,
        cache_discovery=False,
    )

    start_history_id = sync_state.history_id

    if not start_history_id:
        return initial_gmail_sync(user)

    try:

        page_token = None
        new_count = 0
        new_history_id = None

        while True:

            response = service.users().history().list(
                userId="me",
                startHistoryId=start_history_id,
                historyTypes=["messageAdded"],
                pageToken=page_token,
            ).execute()

            for history_item in response.get("history", []):

                for added_message in history_item.get(
                    "messagesAdded", []
                ):

                    message_id = added_message["message"]["id"]

                    message = service.users().messages().get(
                        userId="me",
                        id=message_id,
                        format="full",
                    ).execute()

                    with transaction.atomic():

                        _, created = save_gmail_message(
                            user,
                            message
                        )

                    if created:
                        new_count += 1

            page_token = response.get("nextPageToken")

            if not page_token:

                new_history_id = response.get("historyId")
                break

        if new_history_id:
            sync_state.history_id = str(new_history_id)

        sync_state.last_synced_at = timezone.now()
        sync_state.sync_status = "completed"

        sync_state.save()

        return {
            "status": "completed",
            "new_emails": new_count,
        }

    except HttpError as error:

        # Gmail history ID may have expired
        if error.resp.status == 404:

            sync_state.initial_sync_completed = False
            sync_state.sync_status = "pending"
            sync_state.history_id = None
            sync_state.next_page_token = None

            sync_state.save()

            return initial_gmail_sync(user)

        sync_state.sync_status = "failed"
        sync_state.save()

        raise


# ==========================================
# GOOGLE CALLBACK
# ==========================================

def google_callback(request):

    saved_state = request.session.get("google_oauth_state")
    code_verifier = request.session.get("google_code_verifier")

    # Validate OAuth state
    if not saved_state or request.GET.get("state") != saved_state:

        return HttpResponse(
            "Invalid OAuth state",
            status=400
        )

    if not code_verifier:

        return HttpResponse(
            "Code verifier missing. Please start Google Login again.",
            status=400
        )

    # Create OAuth flow
    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [
                    settings.GOOGLE_REDIRECT_URI
                ],
            }
        },
        scopes=SCOPES,
        redirect_uri=settings.GOOGLE_REDIRECT_URI,
        code_verifier=code_verifier,
    )

    # Exchange authorization code
    try:

        flow.fetch_token(
            authorization_response=request.build_absolute_uri()
        )

    except Exception as error:

        print("GOOGLE AUTH ERROR:", str(error))

        return HttpResponse(
            "Google authentication failed. Please try again.",
            status=400
        )

    credentials = flow.credentials

    # Get Google user profile
    try:

        user_service = build(
            "oauth2",
            "v2",
            credentials=credentials,
            cache_discovery=False,
        )

        profile = user_service.userinfo().get().execute()

    except Exception as error:

        print("GOOGLE PROFILE ERROR:", str(error))

        return HttpResponse(
            "Unable to fetch Google profile.",
            status=400
        )

    email_address = profile["email"].lower()

    # Create or get Django user
    user, created = User.objects.get_or_create(
        username=email_address,
        defaults={
            "email": email_address,
            "first_name": profile.get("given_name", ""),
            "last_name": profile.get("family_name", ""),
        },
    )

    if user.email.lower() != email_address:

        user.email = email_address

        user.save(
            update_fields=["email"]
        )

    # Preserve previous refresh token
    old_token = GoogleToken.objects.filter(
        user=user
    ).first()

    refresh_token = credentials.refresh_token

    if not refresh_token and old_token:
        refresh_token = old_token.refresh_token

    # Save Google credentials
    GoogleToken.objects.update_or_create(
        user=user,
        defaults={
            "access_token": credentials.token or "",
            "refresh_token": refresh_token or "",
            "token_uri": credentials.token_uri or "",
            "client_id": credentials.client_id or "",
            "client_secret": credentials.client_secret or "",
            "scopes": " ".join(
                credentials.scopes or SCOPES
            ),
            "expiry": credentials.expiry,
        },
    )

    # Save user session
    request.session["user_id"] = user.id

    request.session.pop("google_oauth_state", None)
    request.session.pop("google_code_verifier", None)

    # ======================================
    # START CELERY BACKGROUND GMAIL SYNC
    # ======================================

    try:

        # Import locally to avoid circular imports
        from .task import start_gmail_sync

        task = start_gmail_sync.delay(user.id)

        print(
            "GMAIL BACKGROUND SYNC QUEUED:",
            task.id,
            "USER:",
            user.id,
        )

    except Exception as error:

        # Do not block login if Celery is unavailable
        print(
            "GMAIL BACKGROUND TASK ERROR:",
            str(error)
        )

    # Redirect immediately
    return redirect("dashboard")


# ==========================================
# DASHBOARD
# ==========================================

def dashboard(request):

    user_id = request.session.get("user_id")

    if not user_id:
        return redirect("landing")

    try:

        user = User.objects.get(id=user_id)

    except User.DoesNotExist:

        request.session.flush()

        return redirect("landing")

    # User's actual emails
    emails = Email.objects.filter(user=user)

    total_emails = emails.count()

    unread_emails = emails.filter(
        is_read=False
    ).count()

    important_emails = emails.filter(
        is_important=True
    ).count()

    urgent_emails = emails.filter(
        is_urgent=True
    ).count()

    starred_emails = emails.filter(
        is_starred=True
    ).count()

    classified_emails = emails.filter(
        classification_status="classified"
    ).count()

    pending_emails = emails.filter(
        classification_status="pending"
    ).count()

    # Latest emails
    recent_emails = emails.order_by(
        "-received_at"
    )[:10]

    # AI categories and email counts
    categories = EmailCategory.objects.filter(
        is_active=True
    ).annotate(
        email_count=Count(
            "emails",
            filter=Q(emails__user=user)
        )
    ).prefetch_related(
        "subcategories"
    ).order_by("name")

    # Gmail sync information
    sync_state = GmailSyncState.objects.filter(
        user=user
    ).first()

    context = {
        "user": user,
        "total_emails": total_emails,
        "unread_emails": unread_emails,
        "important_emails": important_emails,
        "urgent_emails": urgent_emails,
        "starred_emails": starred_emails,
        "classified_emails": classified_emails,
        "pending_emails": pending_emails,
        "recent_emails": recent_emails,
        "categories": categories,
        "sync_state": sync_state,
    }

    return render(
        request,
        "emails/dashboard.html",
        context
    )

# ==========================================
# COMMIT: INFINITE SCROLL EMAIL API
# PURPOSE: Load emails in small batches with search, filters and sorting.
# ==========================================

def email_list_api(request):
    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse(
            {"success": False, "message": "Login required"},
            status=401
        )

    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        return JsonResponse(
            {"success": False, "message": "User not found"},
            status=401
        )

    emails = Email.objects.filter(user=user)

    # COMMIT: EMAIL SEARCH
    search_query = request.GET.get("q", "").strip()
    if search_query:
        emails = emails.filter(
            Q(sender__icontains=search_query)
            | Q(receiver__icontains=search_query)
            | Q(cc__icontains=search_query)
            | Q(subject__icontains=search_query)
            | Q(snippet__icontains=search_query)
            | Q(body_text__icontains=search_query)
        )

    # COMMIT: EMAIL STATUS FILTERS
    email_filter = request.GET.get("filter", "all").strip().lower()

    if email_filter == "read":
        emails = emails.filter(is_read=True)
    elif email_filter == "unread":
        emails = emails.filter(is_read=False)
    elif email_filter == "important":
        emails = emails.filter(is_important=True)
    elif email_filter == "starred":
        emails = emails.filter(is_starred=True)
    elif email_filter == "urgent":
        emails = emails.filter(is_urgent=True)
    elif email_filter != "all":
        return JsonResponse(
            {"success": False, "message": "Invalid email filter"},
            status=400
        )

    # COMMIT: DATE RANGE FILTER
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()

    if date_from:
        emails = emails.filter(received_at__date__gte=date_from)
    if date_to:
        emails = emails.filter(received_at__date__lte=date_to)

    # COMMIT: NEWEST / OLDEST SORTING
    sort_order = request.GET.get("sort", "newest").strip().lower()
    if sort_order == "oldest":
        emails = emails.order_by("received_at", "id")
        cursor_lookup = "gt"
    elif sort_order == "newest":
        emails = emails.order_by("-received_at", "-id")
        cursor_lookup = "lt"
    else:
        return JsonResponse(
            {"success": False, "message": "Invalid sort order"},
            status=400
        )

    # COMMIT: KEYSET PAGINATION FOR INFINITE SCROLL
    # A stable date + ID cursor prevents duplicates or skipped rows
    # when several emails have the same received_at timestamp.
    cursor_date_raw = request.GET.get("cursor_date", "").strip()
    cursor_id_raw = request.GET.get("cursor_id", "").strip()

    if cursor_date_raw or cursor_id_raw:
        cursor_date = parse_datetime(cursor_date_raw)

        try:
            cursor_id = int(cursor_id_raw)
        except (TypeError, ValueError):
            cursor_id = None

        if cursor_date is None or cursor_id is None:
            return JsonResponse(
                {"success": False, "message": "Invalid email cursor"},
                status=400
            )

        if timezone.is_naive(cursor_date):
            cursor_date = timezone.make_aware(
                cursor_date,
                timezone.get_current_timezone()
            )

        if cursor_lookup == "lt":
            emails = emails.filter(
                Q(received_at__lt=cursor_date)
                | Q(received_at=cursor_date, id__lt=cursor_id)
            )
        else:
            emails = emails.filter(
                Q(received_at__gt=cursor_date)
                | Q(received_at=cursor_date, id__gt=cursor_id)
            )

    # Fetch one extra row to determine whether more emails exist.
    page_size = 30
    batch = list(emails[:page_size + 1])
    has_more = len(batch) > page_size
    batch = batch[:page_size]

    results = []
    for email in batch:
        results.append({
            "id": email.id,
            "sender": email.sender or "",
            "receiver": email.receiver or "",
            "subject": email.subject or "No Subject",
            "snippet": email.snippet or "",
            "received_at": (
                email.received_at.isoformat()
                if email.received_at else None
            ),
            "is_read": email.is_read,
            "is_starred": email.is_starred,
            "is_important": email.is_important,
            "is_urgent": email.is_urgent,
            "detail_url": f"/email/{email.id}/",
        })

    next_cursor = None
    if has_more and batch:
        last_email = batch[-1]
        if last_email.received_at:
            next_cursor = {
                "date": last_email.received_at.isoformat(),
                "id": last_email.id,
            }

    return JsonResponse({
        "success": True,
        "emails": results,
        "has_more": has_more,
        "next_cursor": next_cursor,
        "count": len(results),
        "filter": email_filter,
        "sort": sort_order,
    })


# ==========================================
# COMMIT: EMAIL VIEWER - DETAIL API
# PURPOSE: Load full email content, refreshing body from Gmail when possible.
# SECURITY: A user can only open their own saved emails.
# ==========================================

def email_detail(request, email_id):
    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse(
            {"success": False, "message": "Login required"},
            status=401
        )

    try:
        email = Email.objects.get(
            id=email_id,
            user_id=user_id
        )
    except Email.DoesNotExist:
        return JsonResponse(
            {"success": False, "message": "Email not found"},
            status=404
        )

    # COMMIT: REFRESH SELECTED EMAIL BODY FROM GMAIL
    # This also repairs older database rows whose body was saved as plain text
    # or was empty before HTML extraction was added.
    try:
        user = User.objects.get(id=user_id)
        credentials = get_google_credentials(user)

        if credentials:
            gmail_service = build(
                "gmail",
                "v1",
                credentials=credentials,
                cache_discovery=False
            )

            gmail_message = gmail_service.users().messages().get(
                userId="me",
                id=email.gmail_message_id,
                format="full"
            ).execute()

            fresh_body = decode_email_body(
                gmail_message.get("payload", {})
            )

            if fresh_body and fresh_body != email.body_text:
                email.body_text = fresh_body
                email.save(update_fields=["body_text", "updated_at"])

    except Exception as error:
        # Do not prevent opening a previously synchronized email if Gmail
        # is temporarily unavailable or the token needs re-authentication.
        print("EMAIL BODY REFRESH ERROR:", str(error))

    # Mark email as read in local database.
    if not email.is_read:
        email.is_read = True
        email.save(update_fields=["is_read", "updated_at"])

    return JsonResponse({
        "success": True,
        "email": {
            "id": email.id,
            "sender": email.sender,
            "receiver": email.receiver,
            "cc": email.cc,
            "subject": email.subject,
            "body": email.body_text,
            "snippet": email.snippet,
            "received_at": (
                email.received_at.isoformat()
                if email.received_at else None
            ),
            "is_read": email.is_read,
            "thread_id": email.thread_id,
        }
    })
#=======================================================================================================================#
#-------------------------------------------------------emails-----------------------------------------------------------#
from django.shortcuts import render, redirect
from django.contrib.auth.models import User


# ==========================================
# CATEGORIZED EMAILS PAGE
# ==========================================

def categorized_emails(request):

    # Check custom Google OAuth session
    user_id = request.session.get("user_id")

    if not user_id:
        return redirect("landing")

    # Get logged-in user
    try:
        user = User.objects.get(id=user_id)

    except User.DoesNotExist:
        request.session.flush()
        return redirect("landing")

    # Page context
    context = {
        "user": user,
        "total_categorized": 0,
        "active_category_count": 0,
        "custom_category_count": 0,
        "all_categories": [],
        "category_groups": [],
    }

    # Load categorized emails template
    return render(
        request,
        "emails/categorized_emails.html",
        context
    )
    
    
    #===============================================================================================================#
    
   #---------------------------------------------------------emils catagury-----------------------------------------------------#
   

# Add these imports to emails/views.py if they are not already present.
import base64
import mimetypes
import io
import zipfile
import html as html_lib
from html.parser import HTMLParser
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request as GoogleRequest
from googleapiclient.discovery import build
from .models import GoogleToken


import json

from django.views.decorators.http import require_GET, require_POST
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import render, redirect
from django.contrib.auth.models import User

from .models import Email, EmailCategory, EmailSubCategory


# ============================================================
# CATEGORIZED EMAILS PAGE
# ============================================================

def categorized_emails(request):
    user_id = request.session.get("user_id")
    if not user_id:
        return redirect("landing")

    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        request.session.flush()
        return redirect("landing")

    user_classified = Email.objects.filter(
        user=user,
        classification_status="classified"
    )
    total_categorized = user_classified.filter(category__isnull=False).count()

    # Dropdown contains all active categories, including zero-count categories.
    all_categories = [
        {"id": c.id, "slug": str(c.id), "name": c.name, "icon": c.icon or "📁"}
        for c in EmailCategory.objects.filter(is_active=True).order_by("name")
    ]

    # Visible cards contain only categories with this user's classified emails.
    categories = (
        EmailCategory.objects.filter(is_active=True)
        .annotate(email_count=Count(
            "emails",
            filter=Q(emails__user=user, emails__classification_status="classified"),
            distinct=True
        ))
        .filter(email_count__gt=0)
        .order_by("name")
    )

    category_groups = []
    for category in categories:
        subcategories = (
            EmailSubCategory.objects.filter(category=category)
            .annotate(email_count=Count(
                "emails",
                filter=Q(emails__user=user, emails__classification_status="classified"),
                distinct=True
            ))
            .filter(email_count__gt=0)
            .order_by("name")
        )
        subcategory_list = [
            {"id": s.id, "slug": str(s.id), "name": s.name, "count": s.email_count}
            for s in subcategories
        ]
        category_groups.append({
            "id": category.id,
            "slug": str(category.id),
            "name": category.name,
            "icon": category.icon or "📁",
            "count": category.email_count,
            "subcategories": subcategory_list,
            "subcategory_count": len(subcategory_list),
        })

    return render(request, "emails/categorized_emails.html", {
        "total_categorized": total_categorized,
        "active_category_count": len(category_groups),
        "custom_category_count": 0,
        "all_categories": all_categories,
        "category_groups": category_groups,
    })


# ============================================================
# CATEGORY EMAIL LIST API - RETURNS ALL MATCHING EMAILS (NO PAGINATION)
# ============================================================

@require_GET
def category_emails_api(request):
    user_id = request.session.get("user_id")
    if not user_id:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    category_id = request.GET.get("category_id")
    subcategory_id = request.GET.get("subcategory_id")
    if not category_id:
        return JsonResponse({"success": False, "message": "Category ID required"}, status=400)

    try:
        category = EmailCategory.objects.get(id=category_id, is_active=True)
    except (EmailCategory.DoesNotExist, ValueError, TypeError):
        return JsonResponse({"success": False, "message": "Category not found"}, status=404)

    emails = Email.objects.filter(
        user_id=user_id,
        classification_status="classified",
        category=category
    ).select_related("category", "subcategory")

    if subcategory_id:
        try:
            subcategory = EmailSubCategory.objects.get(id=subcategory_id, category=category)
        except (EmailSubCategory.DoesNotExist, ValueError, TypeError):
            return JsonResponse({"success": False, "message": "Subcategory not found"}, status=404)
        emails = emails.filter(subcategory=subcategory)

    query = (request.GET.get("q") or "").strip()
    if query:
        emails = emails.filter(
            Q(sender__icontains=query) | Q(subject__icontains=query) |
            Q(snippet__icontains=query) | Q(body_text__icontains=query)
        )

    status_filter = request.GET.get("filter", "all")
    if status_filter == "unread":
        emails = emails.filter(is_read=False)
    elif status_filter == "read":
        emails = emails.filter(is_read=True)
    elif status_filter == "important":
        emails = emails.filter(Q(is_important=True) | Q(ai_is_important=True))
    elif status_filter == "starred":
        emails = emails.filter(is_starred=True)
    elif status_filter == "urgent":
        emails = emails.filter(is_urgent=True)

    date_from = request.GET.get("date_from")
    date_to = request.GET.get("date_to")
    if date_from:
        emails = emails.filter(received_at__date__gte=date_from)
    if date_to:
        emails = emails.filter(received_at__date__lte=date_to)

    if request.GET.get("sort") == "oldest":
        emails = emails.order_by("received_at", "id")
    else:
        emails = emails.order_by("-received_at", "-id")

    email_data = [{
        "id": e.id,
        "sender": e.sender,
        "receiver": e.receiver,
        "subject": e.subject,
        "snippet": e.snippet,
        "received_at": e.received_at.isoformat() if e.received_at else None,
        "is_read": e.is_read,
        "is_important": e.is_important or e.ai_is_important,
        "is_starred": e.is_starred,
        "is_urgent": e.is_urgent,
        "category": e.category.name if e.category else "",
        "subcategory": e.subcategory.name if e.subcategory else "",
    } for e in emails]

    return JsonResponse({"success": True, "count": len(email_data), "emails": email_data})


# ============================================================
# CATEGORY SUBCATEGORY API
# ============================================================

@require_GET
def category_subcategories_api(request):

    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "success": False,
            "message": "Login required"
        }, status=401)

    category_id = request.GET.get("category_id")

    if not category_id:
        return JsonResponse({
            "success": False,
            "message": "Category ID required"
        }, status=400)

    try:
        category = EmailCategory.objects.get(
            id=category_id,
            is_active=True
        )
    except (EmailCategory.DoesNotExist, ValueError, TypeError):
        return JsonResponse({
            "success": False,
            "message": "Category not found"
        }, status=404)

    # EmailSubCategory has no is_active field
    subcategories = (
        category.subcategories
        .order_by("name")
        .values("id", "name")
    )

    return JsonResponse({
        "success": True,
        "category_id": category.id,
        "subcategories": list(subcategories)
    })


# ============================================================
# CREATE CATEGORY / SUBCATEGORY API
# ============================================================

@require_POST
def create_email_category(request):

    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "success": False,
            "message": "Login required"
        }, status=401)

    try:
        data = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({
            "success": False,
            "message": "Invalid JSON"
        }, status=400)

    mode = data.get("mode", "custom")

    # --------------------------------------------------------
    # EXISTING CATEGORY SELECTION
    # --------------------------------------------------------

    if mode == "existing":

        category_id = data.get("category_id")
        subcategory_id = data.get("subcategory_id")

        try:
            category = EmailCategory.objects.get(
                id=category_id,
                is_active=True
            )
        except (EmailCategory.DoesNotExist, ValueError, TypeError):
            return JsonResponse({
                "success": False,
                "message": "Invalid category"
            }, status=404)

        subcategory = None

        if subcategory_id:

            try:
                subcategory = EmailSubCategory.objects.get(
                    id=subcategory_id,
                    category=category
                )
            except (
                EmailSubCategory.DoesNotExist,
                ValueError,
                TypeError
            ):
                return JsonResponse({
                    "success": False,
                    "message": "Invalid subcategory"
                }, status=404)

        return JsonResponse({
            "success": True,
            "message": "Existing category selected",
            "category_id": category.id,
            "category": category.name,
            "subcategory_id": (
                subcategory.id if subcategory else None
            ),
            "subcategory": (
                subcategory.name if subcategory else None
            ),
        })

    # --------------------------------------------------------
    # CUSTOM CATEGORY DATA
    # --------------------------------------------------------

    name = (data.get("name") or "").strip()
    parent_id = data.get("parent_id")
    child_name = (data.get("child_name") or "").strip()

    if not name and not parent_id:
        return JsonResponse({
            "success": False,
            "message": "Category name required"
        }, status=400)

    if len(name) > 150 or len(child_name) > 150:
        return JsonResponse({
            "success": False,
            "message": "Name is too long"
        }, status=400)

    # --------------------------------------------------------
    # ADD SUBCATEGORY TO EXISTING CATEGORY
    # --------------------------------------------------------

    if parent_id:

        try:
            parent = EmailCategory.objects.get(
                id=parent_id,
                is_active=True
            )
        except (
            EmailCategory.DoesNotExist,
            ValueError,
            TypeError
        ):
            return JsonResponse({
                "success": False,
                "message": "Parent category not found"
            }, status=404)

        subcategory_name = child_name or name

        if not subcategory_name:
            return JsonResponse({
                "success": False,
                "message": "Subcategory name required"
            }, status=400)

        subcategory, created = EmailSubCategory.objects.get_or_create(
            category=parent,
            name=subcategory_name
        )

        return JsonResponse({
            "success": True,
            "created": created,
            "type": "subcategory",
            "message": (
                "Subcategory created"
                if created
                else "Subcategory already exists"
            ),
            "category_id": parent.id,
            "subcategory_id": subcategory.id,
            "category": parent.name,
            "subcategory": subcategory.name,
        })

    # --------------------------------------------------------
    # CREATE NEW MAIN CATEGORY
    # --------------------------------------------------------

    category, created = EmailCategory.objects.get_or_create(
        name=name,
        defaults={
            "icon": "📁",
            "description": "Custom category created from MailMind AI",
            "is_active": True,
        }
    )

    if not category.is_active:
        return JsonResponse({
            "success": False,
            "message": "Category is inactive"
        }, status=400)

    subcategory = None

    if child_name:
        subcategory, _ = EmailSubCategory.objects.get_or_create(
            category=category,
            name=child_name
        )

    return JsonResponse({
        "success": True,
        "created": created,
        "type": "category",
        "message": (
            "Category created successfully"
            if created
            else "Category already exists"
        ),
        "category_id": category.id,
        "category": category.name,
        "subcategory_id": (
            subcategory.id if subcategory else None
        ),
        "subcategory": (
            subcategory.name if subcategory else None
        ),
    })


# =====================================================================
# EMAIL DETAIL + GMAIL ACTIONS
# Replace your existing email_detail() with this version.
# Add the remaining views below it to the SAME emails/views.py file.
# =====================================================================

def _categorized_user(request):
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    try:
        return User.objects.get(pk=user_id)
    except User.DoesNotExist:
        request.session.flush()
        return None


def _categorized_gmail_service(user):
    """Build Gmail API service from this project's stored GoogleToken."""
    token = GoogleToken.objects.filter(user=user).first()
    if not token or not token.access_token:
        raise ValueError("Gmail is not connected. Please sign in with Google again.")
    scopes = (token.scopes or "https://www.googleapis.com/auth/gmail.modify https://www.googleapis.com/auth/gmail.send").split()
    credentials = Credentials(
        token=token.access_token,
        refresh_token=token.refresh_token or None,
        token_uri=token.token_uri or "https://oauth2.googleapis.com/token",
        client_id=token.client_id or settings.GOOGLE_CLIENT_ID,
        client_secret=token.client_secret or settings.GOOGLE_CLIENT_SECRET,
        scopes=scopes,
        expiry=token.expiry,
    )
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(GoogleRequest())
        token.access_token = credentials.token or ""
        token.expiry = credentials.expiry
        token.save(update_fields=["access_token", "expiry", "updated_at"])
    if not credentials.valid:
        raise ValueError("Gmail authorization expired. Please reconnect Google account.")
    return build("gmail", "v1", credentials=credentials, cache_discovery=False)


def _gmail_decode(data):
    if not data:
        return ""
    try:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")
    except Exception:
        return ""


def _gmail_body_parts(payload):
    plain, html_parts, attachments = [], [], []
    def walk(part):
        part = part or {}
        body = part.get("body") or {}
        filename = part.get("filename") or ""
        if filename or body.get("attachmentId"):
            attachments.append({
                "filename": filename or "Unnamed attachment",
                "mime_type": part.get("mimeType") or "application/octet-stream",
                "attachment_id": body.get("attachmentId") or "",
                "size": body.get("size", 0),
            })
        data = body.get("data")
        mime = part.get("mimeType", "")
        if data and not filename:
            decoded = _gmail_decode(data)
            if mime == "text/plain":
                plain.append(decoded)
            elif mime == "text/html":
                html_parts.append(decoded)
        for child in part.get("parts", []) or []:
            walk(child)
    walk(payload)
    return "\n".join(plain).strip(), "\n".join(html_parts).strip(), attachments


def _safe_email_html(raw_html):
    """Defense in depth; actual display is also inside an unsandboxed-permission iframe."""
    import re
    value = raw_html or ""
    value = re.sub(r"(?is)<\s*(script|iframe|object|embed|form|base|meta)\b[^>]*>.*?<\s*/\s*\1\s*>", "", value)
    value = re.sub(r"(?is)<\s*(script|iframe|object|embed|form|base|meta)\b[^>]*/?\s*>", "", value)
    value = re.sub(r"(?i)\s+on[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", value)
    value = re.sub(r"(?i)(href|src)\s*=\s*([\"'])\s*javascript:[\s\S]*?\2", r'\1="#"', value)
    return value


def _html_to_plain(value):
    class TextExtractor(HTMLParser):
        def __init__(self):
            super().__init__(); self.parts=[]
        def handle_data(self, data): self.parts.append(data)
    parser=TextExtractor()
    try:
        parser.feed(value or "")
        return html_lib.unescape(" ".join(parser.parts)).strip()
    except Exception:
        return re.sub(r"<[^>]+>", " ", value or "").strip()


@require_GET
def email_detail(request, email_id):
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)
    email = Email.objects.filter(user=user, id=email_id).select_related("category", "subcategory").first()
    if not email:
        return JsonResponse({"success": False, "message": "Email not found"}, status=404)
    try:
        service = _categorized_gmail_service(user)
        message = service.users().messages().get(userId="me", id=email.gmail_message_id, format="full").execute()
        payload = message.get("payload", {})
        headers = payload.get("headers", [])
        header_map = {str(h.get("name", "")).lower(): h.get("value", "") for h in headers}
        plain, html_body, attachments = _gmail_body_parts(payload)
        if not html_body and email.body_text and "<html" in email.body_text.lower():
            html_body = email.body_text
        if not plain and email.body_text and "<html" in email.body_text.lower():
            plain = _html_to_plain(email.body_text)
        # Opening the email marks it read in Gmail and in our database.
        if "UNREAD" in message.get("labelIds", []):
            service.users().messages().modify(userId="me", id=email.gmail_message_id, body={"removeLabelIds": ["UNREAD"]}).execute()
        if not email.is_read:
            email.is_read = True
            email.save(update_fields=["is_read", "updated_at"])
        for item in attachments:
            item["download_url"] = f"/email/{email.id}/attachment/{item['attachment_id']}/" if item["attachment_id"] else ""
        return JsonResponse({"success": True, "email": {
            "id": email.id, "gmail_message_id": email.gmail_message_id,
            "sender": header_map.get("from") or email.sender,
            "receiver": header_map.get("to") or email.receiver,
            "cc": header_map.get("cc", email.cc or ""),
            "bcc": header_map.get("bcc", ""),
            "subject": header_map.get("subject") or email.subject,
            "received_at": email.received_at.isoformat() if email.received_at else None,
            "body_text": plain or email.body_text or email.snippet,
            "body_html": _safe_email_html(html_body),
            "snippet": email.snippet,
            "attachments": attachments,
            "category": email.category.name if email.category else "",
            "subcategory": email.subcategory.name if email.subcategory else "",
            "is_read": True, "is_starred": "STARRED" in message.get("labelIds", []) or email.is_starred,
            "is_important": "IMPORTANT" in message.get("labelIds", []) or email.is_important or email.ai_is_important,
            "is_urgent": email.is_urgent,
            "classification_method": getattr(email, "classification_method", "") or "",
        }})
    except Exception as exc:
        # Keep DB text readable if Gmail API cannot be reached; do not render raw HTML as text.
        if email.body_text:
            return JsonResponse({"success": True, "email": {
                "id": email.id, "sender": email.sender, "receiver": email.receiver, "cc": email.cc,
                "bcc": "", "subject": email.subject, "received_at": email.received_at.isoformat() if email.received_at else None,
                "body_text": _html_to_plain(email.body_text) if "<html" in (email.body_text or "").lower() else email.body_text, "body_html": _safe_email_html(email.body_text) if "<html" in (email.body_text or "").lower() else "", "snippet": email.snippet, "attachments": [],
                "category": email.category.name if email.category else "", "subcategory": email.subcategory.name if email.subcategory else "",
                "is_read": email.is_read, "is_starred": email.is_starred,
                "is_important": email.is_important or email.ai_is_important, "is_urgent": email.is_urgent,
                "classification_method": getattr(email, "classification_method", "") or "",
                "warning": "Gmail detail could not be refreshed: " + str(exc),
            }})
        return JsonResponse({"success": False, "message": str(exc)}, status=502)


@require_GET
def email_attachment_download(request, email_id, attachment_id):
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)
    email = Email.objects.filter(user=user, id=email_id).first()
    if not email:
        return JsonResponse({"success": False, "message": "Email not found"}, status=404)
    try:
        service = _categorized_gmail_service(user)
        message = service.users().messages().get(userId="me", id=email.gmail_message_id, format="full").execute()
        found = {}
        def walk(part):
            body = (part or {}).get("body") or {}
            if body.get("attachmentId") == attachment_id:
                found.update({"filename": part.get("filename") or "attachment", "mime": part.get("mimeType") or "application/octet-stream"})
            for child in (part or {}).get("parts", []) or []: walk(child)
        walk(message.get("payload", {}))
        if not found:
            return JsonResponse({"success": False, "message": "Attachment not found"}, status=404)
        item = service.users().messages().attachments().get(userId="me", messageId=email.gmail_message_id, id=attachment_id).execute()
        raw = item.get("data", "")
        content = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        response = HttpResponse(content, content_type=found["mime"])
        safe_name = found["filename"].replace('"', "")
        response["Content-Disposition"] = f'attachment; filename="{safe_name}"'
        return response
    except Exception as exc:
        return JsonResponse({"success": False, "message": str(exc)}, status=502)


@require_GET
def email_attachments_zip(request, email_id):
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)
    email = Email.objects.filter(user=user, id=email_id).first()
    if not email:
        return JsonResponse({"success": False, "message": "Email not found"}, status=404)
    try:
        service = _categorized_gmail_service(user)
        message = service.users().messages().get(userId="me", id=email.gmail_message_id, format="full").execute()
        items=[]
        def walk(part):
            body=(part or {}).get("body") or {}
            if body.get("attachmentId"):
                items.append({"id":body["attachmentId"],"name":(part or {}).get("filename") or "attachment.bin"})
            for child in (part or {}).get("parts",[]) or []: walk(child)
        walk(message.get("payload",{}))
        if not items:
            return JsonResponse({"success":False,"message":"No attachments found"},status=404)
        memory=io.BytesIO()
        with zipfile.ZipFile(memory,"w",zipfile.ZIP_DEFLATED) as archive:
            for item in items:
                result=service.users().messages().attachments().get(userId="me",messageId=email.gmail_message_id,id=item["id"]).execute()
                raw=result.get("data","")
                data=base64.urlsafe_b64decode(raw+"="*(-len(raw)%4))
                archive.writestr(item["name"],data)
        memory.seek(0)
        response=HttpResponse(memory.getvalue(),content_type="application/zip")
        response["Content-Disposition"]='attachment; filename="mailmind_attachments.zip"'
        return response
    except Exception as exc:
        return JsonResponse({"success":False,"message":str(exc)},status=502)


@require_POST
def email_action_api(request, email_id):
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)
    email = Email.objects.filter(user=user, id=email_id).first()
    if not email:
        return JsonResponse({"success": False, "message": "Email not found"}, status=404)
    action = (request.POST.get("action") or "").strip().lower()
    try:
        service = _categorized_gmail_service(user)
        gmail_id = email.gmail_message_id
        if action in {"star", "read", "important", "archive", "delete"}:
            current = service.users().messages().get(userId="me", id=gmail_id, format="minimal").execute()
            labels = set(current.get("labelIds", []))
            add, remove = [], []
            if action == "star":
                (remove if "STARRED" in labels else add).append("STARRED")
                email.is_starred = "STARRED" not in labels
            elif action == "read":
                (remove if "UNREAD" in labels else add).append("UNREAD")
                email.is_read = "UNREAD" in labels
            elif action == "important":
                (remove if "IMPORTANT" in labels else add).append("IMPORTANT")
                email.is_important = "IMPORTANT" not in labels
                if not email.is_important:
                    email.ai_is_important = False
            elif action == "archive":
                remove.append("INBOX")
            elif action == "delete":
                service.users().messages().trash(userId="me", id=gmail_id).execute()
                email.delete()
                return JsonResponse({"success": True, "message": "Moved to Gmail Trash"})
            if add or remove:
                service.users().messages().modify(userId="me", id=gmail_id, body={"addLabelIds": add, "removeLabelIds": remove}).execute()
            if action in {"star", "read", "important"}:
                email.save(update_fields=["is_starred", "is_read", "is_important", "ai_is_important", "updated_at"])
            return JsonResponse({"success": True, "message": {"star":"Star status updated", "read":"Read status updated", "important":"Importance updated", "archive":"Email archived"}[action]})

        reply = (request.POST.get("reply") or "").strip()
        mode = (request.POST.get("mode") or "reply").strip()
        if action == "draft":
            mime = _build_composed_message(service, email, reply, mode, request.FILES.getlist("attachments"), request.POST.get("to", ""))
            raw = base64.urlsafe_b64encode(mime.as_bytes()).decode()
            draft_message = {"raw": raw}
            if email.thread_id:
                draft_message["threadId"] = email.thread_id
            body = {"message": draft_message}
            draft = service.users().drafts().create(userId="me", body=body).execute()
            return JsonResponse({"success": True, "message": "Draft saved in Gmail", "draft_id": draft.get("id")})
        if action in {"send", "forward"}:
            if not reply:
                return JsonResponse({"success": False, "message": "Message cannot be empty"}, status=400)
            if action == "forward" and not (request.POST.get("to") or "").strip():
                return JsonResponse({"success": False, "message": "Enter the recipient email address to forward"}, status=400)
            mime = _build_composed_message(service, email, reply, "forward" if action == "forward" else "reply", request.FILES.getlist("attachments"), request.POST.get("to", ""))
            raw = base64.urlsafe_b64encode(mime.as_bytes()).decode()
            body = {"raw": raw}
            if action == "send" and email.thread_id: body["threadId"] = email.thread_id
            sent = service.users().messages().send(userId="me", body=body).execute()
            return JsonResponse({"success": True, "message": "Email sent successfully", "message_id": sent.get("id")})
        return JsonResponse({"success": False, "message": "Unsupported action"}, status=400)
    except Exception as exc:
        return JsonResponse({"success": False, "message": str(exc)}, status=502)


def _build_composed_message(service, email, body_text, mode, uploaded_files, forward_to=""):
    from email.utils import parseaddr
    original = service.users().messages().get(userId="me", id=email.gmail_message_id, format="metadata", metadataHeaders=["From", "To", "Subject", "Message-ID"]).execute()
    headers = {str(h.get("name", "")).lower(): h.get("value", "") for h in original.get("payload", {}).get("headers", [])}
    if mode == "forward":
        msg = MIMEMultipart("mixed")
        msg["To"] = forward_to.strip()
        msg["Subject"] = "Fwd: " + (headers.get("subject") or email.subject or "No Subject")
    else:
        msg = MIMEMultipart("mixed")
        msg["To"] = headers.get("from") or email.sender
        subject = headers.get("subject") or email.subject or "No Subject"
        msg["Subject"] = subject if subject.lower().startswith("re:") else "Re: " + subject
        if headers.get("message-id"):
            msg["In-Reply-To"] = headers["message-id"]
            msg["References"] = headers["message-id"]
    msg.attach(MIMEText(body_text, "plain", "utf-8"))
    for uploaded in uploaded_files:
        part = MIMEBase(*(uploaded.content_type or "application/octet-stream").split("/", 1))
        part.set_payload(uploaded.read())
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", "attachment", filename=uploaded.name)
        msg.attach(part)
    return msg


@require_POST
def email_ai_reply_api(request, email_id):
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)
    email = Email.objects.filter(user=user, id=email_id).first()
    if not email:
        return JsonResponse({"success": False, "message": "Email not found"}, status=404)
    if not (email.is_important or email.ai_is_important):
        return JsonResponse({"success": False, "message": "AI reply is available only for important emails"}, status=403)
    api_key = getattr(settings, "GROQ_API_KEY", "")
    if not api_key:
        return JsonResponse({"success": False, "message": "GROQ_API_KEY is not configured"}, status=500)
    try:
        service = _categorized_gmail_service(user)
        message = service.users().messages().get(userId="me", id=email.gmail_message_id, format="full").execute()
        plain, _, _ = _gmail_body_parts(message.get("payload", {}))
        prompt = f"Write a professional, concise email reply. Do not invent facts or commitments. Return only the reply text.\nFrom: {email.sender}\nSubject: {email.subject}\nEmail: {(plain or email.body_text or email.snippet)[:10000]}"
        import requests as http_requests
        response = http_requests.post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, json={"model": getattr(settings, "GROQ_EMAIL_MODEL", "openai/gpt-oss-120b"), "messages":[{"role":"user","content":prompt}], "temperature":0.35, "max_tokens":500}, timeout=60)
        if response.status_code != 200:
            return JsonResponse({"success": False, "message": "Groq error: " + response.text[:500]}, status=502)
        draft = response.json().get("choices", [{}])[0].get("message", {}).get("content", "").strip()
        if not draft: return JsonResponse({"success": False, "message": "Groq returned an empty draft"}, status=502)
        # Draft is returned to the editable textarea only. Nothing is sent here.
        return JsonResponse({"success": True, "reply": draft, "message": "Draft generated. Review before sending."})
    except Exception as exc:
        return JsonResponse({"success": False, "message": str(exc)}, status=502)
    
    
    
    
    
    
    #=============================================================================================#if action == "set-category":
    cat_slug = request.POST.get("category_id")
    new_cat = (request.POST.get("new_category_name") or "").strip()
    sub_id = request.POST.get("subcategory_id")
    new_sub = (request.POST.get("new_subcategory_name") or "").strip()

    if new_cat:
        category, _ = EmailCategory.objects.get_or_create(
            slug=slugify(new_cat), defaults={"name": new_cat, "is_active": True})
    else:
        category = EmailCategory.objects.get(slug=cat_slug)

    subcategory = None
    if new_sub:
        subcategory, _ = EmailSubCategory.objects.get_or_create(
            category=category, slug=slugify(new_sub), defaults={"name": new_sub})
    elif sub_id:
        subcategory = EmailSubCategory.objects.get(id=sub_id, category=category)

    email.category = category
    email.subcategory = subcategory
    email.save()
    return JsonResponse({"success": True, "message": "Category updated"})


#==================================================================================================================#

from django.views.decorators.csrf import ensure_csrf_cookie
from django.http import HttpResponse


@ensure_csrf_cookie
@require_GET
def starred_emails_page(request):
    """Dashboard ke andar load hone wala Starred page (HTML fragment)."""
    user = _categorized_user(request)
    if not user:
        # redirect nahi: fetch() landing page ko dashboard me daal deta
        return HttpResponse("Login required", status=401)
    return render(request, "emails/starred.html", {"user": user})


@require_GET
def starred_emails_api(request):
    """Logged-in user ki starred emails (JSON, pagination + search + sort)."""
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    # Sirf isi user ki emails (user=user), isliye dusre ka data kabhi nahi aata
    emails = Email.objects.filter(user=user, is_starred=True).select_related("category", "subcategory")

    query = (request.GET.get("q") or "").strip()
    if query:
        emails = emails.filter(
            Q(sender__icontains=query)
            | Q(subject__icontains=query)
            | Q(snippet__icontains=query)
            | Q(body_text__icontains=query)
        )

    if (request.GET.get("sort") or "newest").lower() == "oldest":
        emails = emails.order_by("received_at", "id")
    else:
        emails = emails.order_by("-received_at", "-id")

    total = emails.count()

    try:
        page = max(1, int(request.GET.get("page", "1")))
    except (TypeError, ValueError):
        page = 1

    page_size = 30
    start = (page - 1) * page_size
    batch = list(emails[start:start + page_size + 1])   # +1 se pata chalta hai aur emails hain ya nahi
    has_more = len(batch) > page_size
    batch = batch[:page_size]

    return JsonResponse({
        "success": True,
        "total": total,
        "page": page,
        "has_more": has_more,
        "emails": [{
            "id": e.id,
            "sender": e.sender or "",
            "subject": e.subject or "No Subject",
            "snippet": e.snippet or "",
            "received_at": e.received_at.isoformat() if e.received_at else None,
            "is_read": e.is_read,
            "is_starred": e.is_starred,
            "is_important": e.is_important or e.ai_is_important,
            "category": e.category.name if e.category else "",
            "subcategory": e.subcategory.name if e.subcategory else "",
        } for e in batch],
    })
#======================importente view=================================================================================================#


@ensure_csrf_cookie
@require_GET
def important_emails_page(request):
    """Dashboard ke andar load hone wala Important page (HTML fragment)."""
    user = _categorized_user(request)
    if not user:
        return HttpResponse("Login required", status=401)
    return render(request, "emails/important.html", {"user": user})


@require_GET
def important_emails_api(request):
    """Logged-in user ki important emails (Gmail IMPORTANT + AI important), JSON."""
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    emails = Email.objects.filter(user=user).filter(
        Q(is_important=True) | Q(ai_is_important=True)
    ).select_related("category", "subcategory")

    query = (request.GET.get("q") or "").strip()
    if query:
        emails = emails.filter(
            Q(sender__icontains=query)
            | Q(subject__icontains=query)
            | Q(snippet__icontains=query)
            | Q(body_text__icontains=query)
        )

    if (request.GET.get("sort") or "newest").lower() == "oldest":
        emails = emails.order_by("received_at", "id")
    else:
        emails = emails.order_by("-received_at", "-id")

    total = emails.count()

    try:
        page = max(1, int(request.GET.get("page", "1")))
    except (TypeError, ValueError):
        page = 1

    page_size = 30
    start = (page - 1) * page_size
    batch = list(emails[start:start + page_size + 1])
    has_more = len(batch) > page_size
    batch = batch[:page_size]

    return JsonResponse({
        "success": True,
        "total": total,
        "page": page,
        "has_more": has_more,
        "emails": [{
            "id": e.id,
            "sender": e.sender or "",
            "subject": e.subject or "No Subject",
            "snippet": e.snippet or "",
            "received_at": e.received_at.isoformat() if e.received_at else None,
            "is_read": e.is_read,
            "is_starred": e.is_starred,
            "is_important": True,
            "ai_only": bool(e.ai_is_important and not e.is_important),   # sirf AI ne important mana
            "category": e.category.name if e.category else "",
            "subcategory": e.subcategory.name if e.subcategory else "",
        } for e in batch],
    })


@require_POST
def important_unmark_api(request, email_id):
    """
    Important hata do: Gmail se IMPORTANT label hatata hai aur DB me
    is_important + ai_is_important dono False karta hai.
    (email_action_api ka "important" toggle AI-only emails par galat chalta, isliye alag endpoint.)
    """
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    email = Email.objects.filter(user=user, id=email_id).first()
    if not email:
        return JsonResponse({"success": False, "message": "Email not found"}, status=404)

    try:
        service = _categorized_gmail_service(user)
        service.users().messages().modify(
            userId="me",
            id=email.gmail_message_id,
            body={"removeLabelIds": ["IMPORTANT"]},
        ).execute()
    except Exception as exc:
        return JsonResponse({"success": False, "message": str(exc)}, status=502)

    email.is_important = False
    email.ai_is_important = False
    email.save(update_fields=["is_important", "ai_is_important", "updated_at"])
    return JsonResponse({"success": True, "message": "Removed from Important"})
#=================================Urgent=========================================================================================#



@ensure_csrf_cookie
@require_GET
def urgent_emails_page(request):
    """Dashboard ke andar load hone wala Urgent page (HTML fragment)."""
    user = _categorized_user(request)
    if not user:
        return HttpResponse("Login required", status=401)
    return render(request, "emails/urgent.html", {"user": user})


@require_GET
def urgent_emails_api(request):
    """Logged-in user ki urgent emails (is_urgent=True), JSON."""
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    # user=user: sirf apni emails
    emails = Email.objects.filter(user=user, is_urgent=True).select_related("category", "subcategory")

    query = (request.GET.get("q") or "").strip()
    if query:
        emails = emails.filter(
            Q(sender__icontains=query)
            | Q(subject__icontains=query)
            | Q(snippet__icontains=query)
            | Q(body_text__icontains=query)
        )

    if (request.GET.get("sort") or "newest").lower() == "oldest":
        emails = emails.order_by("received_at", "id")
    else:
        emails = emails.order_by("-received_at", "-id")

    total = emails.count()

    try:
        page = max(1, int(request.GET.get("page", "1")))
    except (TypeError, ValueError):
        page = 1

    page_size = 30
    start = (page - 1) * page_size
    batch = list(emails[start:start + page_size + 1])
    has_more = len(batch) > page_size
    batch = batch[:page_size]

    return JsonResponse({
        "success": True,
        "total": total,
        "page": page,
        "has_more": has_more,
        "emails": [{
            "id": e.id,
            "sender": e.sender or "",
            "subject": e.subject or "No Subject",
            "snippet": e.snippet or "",
            "received_at": e.received_at.isoformat() if e.received_at else None,
            "is_read": e.is_read,
            "is_starred": e.is_starred,
            "is_urgent": True,
            "category": e.category.name if e.category else "",
            "subcategory": e.subcategory.name if e.subcategory else "",
        } for e in batch],
    })


@require_POST
def urgent_unmark_api(request, email_id):
    """Urgent hata do. Urgent sirf MailMind ka apna flag hai (Gmail label nahi), isliye sirf DB update hota hai."""
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    email = Email.objects.filter(user=user, id=email_id).first()
    if not email:
        return JsonResponse({"success": False, "message": "Email not found"}, status=404)

    email.is_urgent = False
    email.save(update_fields=["is_urgent", "updated_at"])
    return JsonResponse({"success": True, "message": "Removed from Urgent"})


# ==============================unread===========================================================#


@ensure_csrf_cookie
@require_GET
def unread_emails_page(request):
    """Dashboard ke andar load hone wala Unread page (HTML fragment)."""
    user = _categorized_user(request)
    if not user:
        return HttpResponse("Login required", status=401)
    return render(request, "emails/unread.html", {"user": user})


@require_GET
def unread_emails_api(request):
    """Logged-in user ki unread emails (is_read=False), JSON."""
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    # user=user: sirf apni emails
    emails = Email.objects.filter(user=user, is_read=False).select_related("category", "subcategory")

    query = (request.GET.get("q") or "").strip()
    if query:
        emails = emails.filter(
            Q(sender__icontains=query)
            | Q(subject__icontains=query)
            | Q(snippet__icontains=query)
            | Q(body_text__icontains=query)
        )

    if (request.GET.get("sort") or "newest").lower() == "oldest":
        emails = emails.order_by("received_at", "id")
    else:
        emails = emails.order_by("-received_at", "-id")

    total = emails.count()

    try:
        page = max(1, int(request.GET.get("page", "1")))
    except (TypeError, ValueError):
        page = 1

    page_size = 30
    start = (page - 1) * page_size
    batch = list(emails[start:start + page_size + 1])
    has_more = len(batch) > page_size
    batch = batch[:page_size]

    return JsonResponse({
        "success": True,
        "total": total,
        "page": page,
        "has_more": has_more,
        "emails": [{
            "id": e.id,
            "sender": e.sender or "",
            "subject": e.subject or "No Subject",
            "snippet": e.snippet or "",
            "received_at": e.received_at.isoformat() if e.received_at else None,
            "is_read": False,
            "is_starred": e.is_starred,
            "is_important": e.is_important or e.ai_is_important,
            "category": e.category.name if e.category else "",
            "subcategory": e.subcategory.name if e.subcategory else "",
        } for e in batch],
    })


@require_POST
def unread_mark_read_api(request, email_id):
    """
    Ek email ko read mark karo: Gmail se UNREAD label hatata hai + DB me is_read=True.
    (Seedha 'remove' karta hai, toggle nahi, isliye Gmail aur DB ke beech mismatch ho to bhi galat nahi palatta.)
    """
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    email = Email.objects.filter(user=user, id=email_id).first()
    if not email:
        return JsonResponse({"success": False, "message": "Email not found"}, status=404)

    try:
        service = _categorized_gmail_service(user)
        service.users().messages().modify(
            userId="me",
            id=email.gmail_message_id,
            body={"removeLabelIds": ["UNREAD"]},
        ).execute()
    except Exception as exc:
        return JsonResponse({"success": False, "message": str(exc)}, status=502)

    email.is_read = True
    email.save(update_fields=["is_read", "updated_at"])
    return JsonResponse({"success": True, "message": "Marked as read"})


@require_POST
def unread_mark_all_read_api(request):
    """Is user ki saari unread emails ek saath read mark (Gmail batchModify + DB)."""
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    unread = Email.objects.filter(user=user, is_read=False)
    gmail_ids = list(unread.values_list("gmail_message_id", flat=True))
    if not gmail_ids:
        return JsonResponse({"success": True, "message": "No unread emails", "count": 0})

    try:
        service = _categorized_gmail_service(user)
        # Gmail batchModify me ek baar me max 1000 ids
        for i in range(0, len(gmail_ids), 1000):
            service.users().messages().batchModify(
                userId="me",
                body={"ids": gmail_ids[i:i + 1000], "removeLabelIds": ["UNREAD"]},
            ).execute()
    except Exception as exc:
        return JsonResponse({"success": False, "message": str(exc)}, status=502)

    count = unread.update(is_read=True, updated_at=timezone.now())
    return JsonResponse({"success": True, "message": f"{count} emails marked as read", "count": count})

#===============================Sent============================================================#



def _sent_queryset(user):
    """
    User ki bheji hui emails: Gmail label SENT wali, ya jinka From user ka apna email ho.
    Drafts aur Trash wali emails nahi aati.
    """
    sent_filter = Q(gmail_labels__icontains="SENT")
    my_email = (user.email or user.username or "").strip().lower()
    if my_email:   # khali string se icontains sab match kar deta, isliye guard
        sent_filter |= Q(sender__icontains=my_email)

    return (
        Email.objects.filter(user=user)
        .filter(sent_filter)
        .exclude(gmail_labels__icontains="DRAFT")
        .exclude(gmail_labels__icontains="TRASH")
        .select_related("category", "subcategory")
    )


@ensure_csrf_cookie
@require_GET
def sent_emails_page(request):
    """Dashboard ke andar load hone wala Sent page (HTML fragment)."""
    user = _categorized_user(request)
    if not user:
        return HttpResponse("Login required", status=401)
    return render(request, "emails/sent.html", {"user": user})


@require_GET
def sent_emails_api(request):
    """Logged-in user ki bheji hui emails, JSON (search + sort + pagination)."""
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    emails = _sent_queryset(user)

    query = (request.GET.get("q") or "").strip()
    if query:
        emails = emails.filter(
            Q(receiver__icontains=query)
            | Q(cc__icontains=query)
            | Q(subject__icontains=query)
            | Q(snippet__icontains=query)
            | Q(body_text__icontains=query)
        )

    if (request.GET.get("sort") or "newest").lower() == "oldest":
        emails = emails.order_by("received_at", "id")
    else:
        emails = emails.order_by("-received_at", "-id")

    total = emails.count()

    try:
        page = max(1, int(request.GET.get("page", "1")))
    except (TypeError, ValueError):
        page = 1

    page_size = 30
    start = (page - 1) * page_size
    batch = list(emails[start:start + page_size + 1])
    has_more = len(batch) > page_size
    batch = batch[:page_size]

    return JsonResponse({
        "success": True,
        "total": total,
        "page": page,
        "has_more": has_more,
        "emails": [{
            "id": e.id,
            "receiver": e.receiver or "",
            "cc": e.cc or "",
            "subject": e.subject or "No Subject",
            "snippet": e.snippet or "",
            "received_at": e.received_at.isoformat() if e.received_at else None,
            "has_attachment": getattr(e, "has_attachment", False),
            "category": e.category.name if e.category else "",
            "subcategory": e.subcategory.name if e.subcategory else "",
        } for e in batch],
    })


@require_POST
def sent_sync_api(request):
    """
    Gmail se latest 50 SENT mails dekhta hai aur jo database me nahi hain unhe save karta hai.
    (App se ya Gmail/phone se bheji nayi mails bhi aa jati hain.)
    """
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    try:
        service = _categorized_gmail_service(user)
        response = service.users().messages().list(
            userId="me", labelIds=["SENT"], maxResults=50
        ).execute()
        ids = [m["id"] for m in response.get("messages", [])]

        existing = set(
            Email.objects.filter(user=user, gmail_message_id__in=ids)
            .values_list("gmail_message_id", flat=True)
        )

        new_count = 0
        for message_id in ids:
            if message_id in existing:
                continue
            message = service.users().messages().get(
                userId="me", id=message_id, format="full"
            ).execute()
            save_gmail_message(user, message)
            new_count += 1

        return JsonResponse({"success": True, "new": new_count})
    except Exception as exc:
        return JsonResponse({"success": False, "message": str(exc)}, status=502)
#========================================Drafts====================================================#
# ============================================================
# DRAFTS EMAILS PAGE + API
# ============================================================
import base64
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST
from django.http import HttpResponse, JsonResponse


def _drafts_queryset(user):
    """
    User ke Gmail drafts.
    Gmail draft messages par labelIds = ['DRAFT'] hota hai.
    Isliye gmail_labels me DRAFT hone wali emails = drafts.
    Trash wali drafts exclude.
    """
    return (
        Email.objects.filter(user=user)
        .filter(
            Q(gmail_labels__icontains="DRAFT")
            | Q(classification_status="draft")  # future-safe (agar kabhi draft flag add ho)
        )
        .exclude(gmail_labels__icontains="TRASH")
        .select_related("category", "subcategory")
    )


@ensure_csrf_cookie
@require_GET
def drafts_emails_page(request):
    """Dashboard ke andar load hone wala Drafts page (HTML fragment)."""
    user = _categorized_user(request)
    if not user:
        return HttpResponse("Login required", status=401)
    return render(request, "emails/drafts.html", {"user": user})


@require_GET
def drafts_emails_api(request):
    """Logged-in user ki draft emails, JSON (search + sort + pagination)."""
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    emails = _drafts_queryset(user)

    # Search
    query = (request.GET.get("q") or "").strip()
    if query:
        emails = emails.filter(
            Q(receiver__icontains=query)
            | Q(cc__icontains=query)
            | Q(subject__icontains=query)
            | Q(snippet__icontains=query)
            | Q(body_text__icontains=query)
        )

    # Sort
    if (request.GET.get("sort") or "newest").lower() == "oldest":
        emails = emails.order_by("received_at", "id")
    else:
        emails = emails.order_by("-received_at", "-id")

    total = emails.count()

    # Pagination
    try:
        page = max(1, int(request.GET.get("page", "1")))
    except (TypeError, ValueError):
        page = 1

    page_size = 30
    start = (page - 1) * page_size
    batch = list(emails[start:start + page_size + 1])
    has_more = len(batch) > page_size
    batch = batch[:page_size]

    return JsonResponse({
        "success": True,
        "total": total,
        "page": page,
        "has_more": has_more,
        "emails": [{
            "id": e.id,
            "receiver": e.receiver or "",
            "cc": e.cc or "",
            "subject": e.subject or "(No Subject)",
            "snippet": e.snippet or "",
            "received_at": e.received_at.isoformat() if e.received_at else None,
            "category": e.category.name if e.category else "",
            "subcategory": e.subcategory.name if e.subcategory else "",
        } for e in batch],
    })


@require_POST
def drafts_sync_api(request):
    """
    Gmail se latest 50 DRAFT messages fetch karke database me save karta hai.
    (App se ya Gmail/phone se bani nayi drafts bhi aa jayengi.)
    """
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    try:
        service = _categorized_gmail_service(user)
        response = service.users().messages().list(
            userId="me", labelIds=["DRAFT"], maxResults=50
        ).execute()
        ids = [m["id"] for m in response.get("messages", [])]

        existing = set(
            Email.objects.filter(user=user, gmail_message_id__in=ids)
            .values_list("gmail_message_id", flat=True)
        )

        new_count = 0
        for message_id in ids:
            if message_id in existing:
                continue
            message = service.users().messages().get(
                userId="me", id=message_id, format="full"
            ).execute()
            save_gmail_message(user, message)
            new_count += 1

        return JsonResponse({"success": True, "new": new_count})
    except Exception as exc:
        return JsonResponse({"success": False, "message": str(exc)}, status=502)


@require_POST
def draft_delete_api(request, email_id):
    """
    Draft delete: Gmail draft ko permanently delete karta hai + DB row hata deta hai.
    """
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    email = Email.objects.filter(user=user, id=email_id).first()
    if not email:
        return JsonResponse({"success": False, "message": "Draft not found"}, status=404)

    try:
        service = _categorized_gmail_service(user)

        # Step 1: Gmail draft id nikaalo (message id ≠ draft id)
        draft_id = None
        try:
            draft_list = service.users().drafts().list(userId="me", maxResults=500).execute()
            for d in draft_list.get("drafts", []):
                if d.get("message", {}).get("id") == email.gmail_message_id:
                    draft_id = d.get("id")
                    break
        except Exception:
            draft_id = None

        if draft_id:
            service.users().drafts().delete(userId="me", id=draft_id).execute()
        else:
            # Fallback: message hi trash kar do
            service.users().messages().trash(
                userId="me", id=email.gmail_message_id
            ).execute()

    except Exception as exc:
        return JsonResponse({"success": False, "message": str(exc)}, status=502)

    email.delete()
    return JsonResponse({"success": True, "message": "Draft deleted"})
#==============================myprofile====================================================#

# ============================================================
# MY PROFILE PAGE + API
# ============================================================
import base64
import re
from django.contrib.auth.models import User
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST
from django.http import HttpResponse, JsonResponse
from .models import Email, GoogleToken, GmailSyncState


@ensure_csrf_cookie
@require_GET
def profile_page(request):
    """Dashboard ke andar load hone wala My Profile page (HTML fragment)."""
    user = _categorized_user(request)
    if not user:
        return HttpResponse("Login required", status=401)
    return render(request, "emails/profile.html", {"user": user})


@require_GET
def profile_data_api(request):
    """
    Profile page ka data:
      - user info (name, email, username, join date)
      - counts (total, unread, starred, important, urgent, drafts, categorized, sent)
      - google connection status
      - gmail sync status
      - avatar (Google profile pic agar available, warna initial)
    """
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    emails = Email.objects.filter(user=user)

    # ---- Counts ----
    counts = {
        "total":       emails.count(),
        "unread":      emails.filter(is_read=False).count(),
        "read":        emails.filter(is_read=True).count(),
        "starred":     emails.filter(is_starred=True).count(),
        "important":   emails.filter(Q(is_important=True) | Q(ai_is_important=True)).count(),
        "urgent":      emails.filter(is_urgent=True).count(),
        "classified":  emails.filter(classification_status="classified").count(),
        "pending":     emails.filter(classification_status="pending").count(),
        "sent":        emails.filter(gmail_labels__icontains="SENT")
                            .exclude(gmail_labels__icontains="DRAFT")
                            .exclude(gmail_labels__icontains="TRASH").count(),
        "drafts":      emails.filter(gmail_labels__icontains="DRAFT")
                            .exclude(gmail_labels__icontains="TRASH").count(),
    }

    # ---- Google / Gmail status ----
    token = GoogleToken.objects.filter(user=user).first()
    sync_state = GmailSyncState.objects.filter(user=user).first()

    google_connected = bool(token and (token.access_token or token.refresh_token))
    gmail_sync = {
        "connected":            google_connected,
        "initial_completed":    bool(sync_state and sync_state.initial_sync_completed),
        "sync_status":          sync_state.sync_status if sync_state else "not_started",
        "synced_messages":      sync_state.synced_messages if sync_state else 0,
        "total_messages":       sync_state.total_messages if sync_state else 0,
        "last_synced_at":       (sync_state.last_synced_at.isoformat()
                                 if sync_state and sync_state.last_synced_at else None),
        "scopes":               (token.scopes.split() if token and token.scopes else []),
    }

    # ---- Avatar ----
    # Google profile pic hum store nahi karte, isliye initials dete hain.
    initials = ((user.first_name or user.username or "U")[:1] +
                (user.last_name[:1] if user.last_name else "")).upper()

    return JsonResponse({
        "success": True,
        "profile": {
            "id":         user.id,
            "username":   user.username,
            "email":      user.email,
            "first_name": user.first_name,
            "last_name":  user.last_name,
            "full_name":  (user.get_full_name() or user.username),
            "initials":   initials or "U",
            "is_staff":   user.is_staff,
            "is_superuser": user.is_superuser,
            "is_active":  user.is_active,
            "date_joined":  user.date_joined.isoformat() if user.date_joined else None,
            "last_login":   user.last_login.isoformat() if user.last_login else None,
        },
        "counts": counts,
        "gmail":  gmail_sync,
    })


@require_POST
def profile_update_api(request):
    """
    Profile update: first_name, last_name, email.
    Email update karte waqt check karta hai ki wo duplicate na ho.
    """
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    try:
        data = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"success": False, "message": "Invalid JSON"}, status=400)

    first_name = (data.get("first_name") or "").strip()
    last_name  = (data.get("last_name")  or "").strip()
    email      = (data.get("email")      or "").strip().lower()

    # ---- Validation ----
    if len(first_name) > 150 or len(last_name) > 150:
        return JsonResponse({"success": False, "message": "Name too long"}, status=400)

    if email:
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            return JsonResponse({"success": False, "message": "Invalid email address"}, status=400)
        if User.objects.exclude(pk=user.pk).filter(email__iexact=email).exists():
            return JsonResponse({"success": False, "message": "This email is already used by another account"}, status=400)

    # ---- Apply ----
    user.first_name = first_name
    user.last_name  = last_name
    if email:
        user.email = email
    user.save()

    return JsonResponse({
        "success": True,
        "message": "Profile updated",
        "profile": {
            "first_name": user.first_name,
            "last_name":  user.last_name,
            "email":      user.email,
            "full_name":  (user.get_full_name() or user.username),
        },
    })
    
    
# ============================================================
# LOGOUT
# ============================================================
from django.views.decorators.http import require_http_methods, require_POST
from django.views.decorators.csrf import ensure_csrf_cookie


def _do_logout(request):
    """Custom session clear karo (Google OAuth wala session)."""
    # Django auth user bhi ho sakta hai — use bhi logout karo
    try:
        from django.contrib.auth import logout as auth_logout
        if request.user.is_authenticated:
            auth_logout(request)
    except Exception:
        pass

    # Poore session ko flush karo (user_id, google_oauth_state, etc.)
    request.session.flush()


@ensure_csrf_cookie
@require_http_methods(["GET", "POST"])
def logout_page(request):
    """
    /logout/ — Confirmation page (GET) ya direct logout (POST).
    Dashboard ke andar load hoga (SPA style), aur direct URL se bhi khulega.
    """
    user_id = request.session.get("user_id")

    # Not logged in — seedha landing par bhej do
    if not user_id:
        return redirect("landing")

    # POST = user ne "Yes, logout" dabaya
    if request.method == "POST":
        _do_logout(request)
        return redirect("landing")

    # GET = confirmation page dikhao
    user = None
    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        request.session.flush()
        return redirect("landing")

    # Dashboard ke andar fragment ke roop me load ho to wahi HTML
    # Direct URL par khula to same HTML (bina base template ke).
    return render(request, "emails/logout.html", {"user": user})


@require_POST
def logout_confirm_api(request):
    """
    POST /logout/confirm/ — AJAX se logout (SPA ke liye).
    Frontend fetch se call karega, JSON response milega.
    """
    if not request.session.get("user_id"):
        return JsonResponse({"success": True, "message": "Already logged out"})

    _do_logout(request)
    return JsonResponse({
        "success": True,
        "message": "Logged out successfully",
        "redirect": "/",
    })
    
    
    
#==============================catagurized -panl-pg -================================================#
# =====================================================================
# MAIL PANEL (pg-mail-panel) BACKEND  -  views.py ke BILKUL NEECHE paste karo
#
# Ye block self-contained hai (apne imports ke saath). Python me jo function baad me
# define hota hai wahi chalta hai, isliye ye purane email_detail, email_attachment_download,
# email_attachments_zip, email_action_api, _build_composed_message, email_ai_reply_api,
# _gmail_body_parts, _safe_email_html, _html_to_plain ko apne aap override kar deta hai.
# (Chaho to purane wale delete bhi kar sakte ho, aur neeche wala adhoora
#  `set-category` ka code (#====if action == "set-category" ...) bhi hata do.)
#
# Actions: Reply, AI Reply, Forward, Star, Mark read, Mark important,
#          Categories Customize, Archive, Delete, Download Attachments, Print
# =====================================================================

import io
import os
import re
import json
import base64
import zipfile
import traceback
import html as html_lib
from html.parser import HTMLParser

from email import encoders
from email.header import Header
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from django.conf import settings
from django.core.files.base import ContentFile
from django.http import FileResponse, HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from datetime import timezone as dt_timezone

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request as GoogleRequest

from .models import DownloadedFile, Email, EmailCategory, EmailSubCategory, GoogleToken


# ---------------------------------------------------------------------
# GMAIL SERVICE  (token expire hone par khud refresh; timezone bug fixed)
# ---------------------------------------------------------------------

def _naive_utc(value):
    """google-auth naive UTC datetime expect karta hai."""
    if value is None:
        return None
    if timezone.is_aware(value):
        return value.astimezone(dt_timezone.utc).replace(tzinfo=None)
    return value


def _aware_utc(value):
    if value is None:
        return None
    if timezone.is_naive(value):
        return value.replace(tzinfo=dt_timezone.utc)
    return value


def _panel_gmail_service(user):
    token = GoogleToken.objects.filter(user=user).first()
    if not token or not (token.access_token or token.refresh_token):
        raise ValueError("Gmail is not connected. Please sign in with Google again.")

    credentials = Credentials(
        token=token.access_token or None,
        refresh_token=token.refresh_token or None,
        token_uri=token.token_uri or "https://oauth2.googleapis.com/token",
        client_id=token.client_id or settings.GOOGLE_CLIENT_ID,
        client_secret=token.client_secret or settings.GOOGLE_CLIENT_SECRET,
        scopes=(token.scopes or "").split() or None,
        expiry=_naive_utc(token.expiry),
    )

    if credentials.refresh_token and (not credentials.token or credentials.expired):
        credentials.refresh(GoogleRequest())
        token.access_token = credentials.token or ""
        token.expiry = _aware_utc(credentials.expiry)
        token.save(update_fields=["access_token", "expiry", "updated_at"])

    if not credentials.valid:
        raise ValueError("Gmail authorization expired. Please sign in with Google again.")

    return build("gmail", "v1", credentials=credentials, cache_discovery=False)


# Baaki pages (starred / important / sent ...) bhi isi fixed version ko use karein
_categorized_gmail_service = _panel_gmail_service


def _gmail_error(exc):
    if isinstance(exc, HttpError):
        try:
            message = json.loads(exc.content.decode("utf-8")).get("error", {}).get("message", "")
        except Exception:
            message = ""
        status = getattr(exc.resp, "status", 502)
        if status in (401, 403):
            return (message or "Gmail permission error") + " - please sign in with Google again."
        return message or str(exc)
    return str(exc)


# ---------------------------------------------------------------------
# BODY / ATTACHMENT HELPERS
# ---------------------------------------------------------------------

def _b64decode(raw):
    raw = raw or ""
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def _collect_attachments(payload):
    """Payload ki saari attachments (index ke saath). Download isi index se hota hai."""
    items = []

    def walk(part):
        part = part or {}
        body = part.get("body") or {}
        filename = part.get("filename") or ""
        if filename and (body.get("attachmentId") or body.get("data")):
            items.append({
                "index": len(items),
                "filename": filename,
                "mime_type": part.get("mimeType") or "application/octet-stream",
                "attachment_id": body.get("attachmentId") or "",
                "inline_data": body.get("data") or "",
                "size": body.get("size", 0),
            })
        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)
    return items


def _attachment_bytes(service, gmail_message_id, attachment):
    if attachment["attachment_id"]:
        result = service.users().messages().attachments().get(
            userId="me", messageId=gmail_message_id, id=attachment["attachment_id"]
        ).execute()
        return _b64decode(result.get("data", ""))
    return _b64decode(attachment.get("inline_data", ""))


def _save_download(user, email_obj, attachment, content):
    """Downloaded file ko is user ke DownloadedFile table me save karta hai."""
    name = os.path.basename(attachment["filename"]) or "attachment"
    size = len(content)
    existing = DownloadedFile.objects.filter(
        user=user, email=email_obj, filename=name, file_size=size
    ).first()
    if existing:
        return existing
    record = DownloadedFile(
        user=user,
        email=email_obj,
        gmail_attachment_id=(attachment.get("attachment_id") or "")[:500],
        filename=name[:500],
        mime_type=(attachment.get("mime_type") or "")[:255],
        file_size=size,
    )
    record.file.save(name[:120], ContentFile(content), save=True)
    return record


def _gmail_body_parts(payload):
    """(plain_text, html, attachments)"""
    plain, html_parts = [], []

    def walk(part):
        part = part or {}
        body = part.get("body") or {}
        data = body.get("data")
        mime = (part.get("mimeType") or "").lower()
        if data and not part.get("filename"):
            try:
                decoded = _b64decode(data).decode("utf-8", errors="replace")
            except Exception:
                decoded = ""
            if mime == "text/plain":
                plain.append(decoded)
            elif mime == "text/html":
                html_parts.append(decoded)
        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)
    return "\n".join(plain).strip(), "\n".join(html_parts).strip(), _collect_attachments(payload)


def _safe_email_html(raw_html):
    """Extra safety; asli protection sandboxed iframe (bina scripts) hai."""
    value = raw_html or ""
    value = re.sub(r"(?is)<\s*(script|iframe|object|embed|form|base|meta)\b[^>]*>.*?<\s*/\s*\1\s*>", "", value)
    value = re.sub(r"(?is)<\s*(script|iframe|object|embed|form|base|meta)\b[^>]*/?\s*>", "", value)
    value = re.sub(r"(?i)\s+on[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", value)
    value = re.sub(r"(?i)(href|src)\s*=\s*([\"'])\s*javascript:[\s\S]*?\2", r'\1="#"', value)
    return value


def _html_to_plain(value):
    class TextExtractor(HTMLParser):
        def __init__(self):
            super().__init__()
            self.parts = []

        def handle_data(self, data):
            self.parts.append(data)

    parser = TextExtractor()
    try:
        parser.feed(value or "")
        return html_lib.unescape(" ".join(parser.parts)).strip()
    except Exception:
        return re.sub(r"<[^>]+>", " ", value or "").strip()


def _looks_like_html(text):
    return bool(re.search(r"<(html|head|body|div|table|p|br|span|a|img|style|center|font)\b", text or "", re.I))


def _email_state(email_obj):
    return {
        "is_read": email_obj.is_read,
        "is_starred": email_obj.is_starred,
        "is_important": bool(email_obj.is_important or email_obj.ai_is_important),
        "is_archived": email_obj.is_archived,
        "is_urgent": email_obj.is_urgent,
    }


def _get_user_email(request, email_id):
    """(user, email, error_response). Sirf logged-in user ki apni email milti hai."""
    user = _categorized_user(request)
    if not user:
        return None, None, JsonResponse({"success": False, "message": "Login required"}, status=401)
    email_obj = (
        Email.objects.filter(user=user, id=email_id)
        .select_related("category", "subcategory")
        .first()
    )
    if not email_obj:
        return user, None, JsonResponse({"success": False, "message": "Email not found"}, status=404)
    return user, email_obj, None


# ---------------------------------------------------------------------
# EMAIL DETAIL  (panel open hone par)
# ---------------------------------------------------------------------

@require_GET
def email_detail(request, email_id):
    user, email_obj, error = _get_user_email(request, email_id)
    if error:
        return error

    category_name = email_obj.category.name if email_obj.category else ""
    subcategory_name = email_obj.subcategory.name if email_obj.subcategory else ""
    classification = getattr(email_obj, "classification_status", "") or ""

    try:
        service = _panel_gmail_service(user)
        message = service.users().messages().get(
            userId="me", id=email_obj.gmail_message_id, format="full"
        ).execute()

        payload = message.get("payload", {})
        labels = set(message.get("labelIds", []))
        header_map = {
            str(h.get("name", "")).lower(): h.get("value", "")
            for h in payload.get("headers", [])
        }
        plain, html_body, attachments = _gmail_body_parts(payload)

        # Live Gmail data DB me sync
        email_obj.is_starred = "STARRED" in labels
        email_obj.is_important = "IMPORTANT" in labels
        email_obj.has_attachment = bool(attachments)
        email_obj.is_archived = (
            "INBOX" not in labels and not ({"SENT", "DRAFT", "TRASH", "SPAM"} & labels)
        )
        fresh_body = html_body or plain
        if fresh_body and fresh_body != email_obj.body_text:
            email_obj.body_text = fresh_body

        # Email kholte hi Gmail aur DB dono me read
        if "UNREAD" in labels:
            service.users().messages().modify(
                userId="me", id=email_obj.gmail_message_id,
                body={"removeLabelIds": ["UNREAD"]}
            ).execute()
        email_obj.is_read = True
        email_obj.save()

        for item in attachments:
            item["download_url"] = f"/email/{email_obj.id}/attachment/{item['index']}/"
            item.pop("inline_data", None)

        return JsonResponse({"success": True, "email": {
            "id": email_obj.id,
            "gmail_message_id": email_obj.gmail_message_id,
            "thread_id": email_obj.thread_id,
            "sender": header_map.get("from") or email_obj.sender,
            "receiver": header_map.get("to") or email_obj.receiver,
            "cc": header_map.get("cc", email_obj.cc or ""),
            "bcc": header_map.get("bcc", ""),
            "subject": header_map.get("subject") or email_obj.subject,
            "received_at": email_obj.received_at.isoformat() if email_obj.received_at else None,
            "body_text": plain or _html_to_plain(html_body) or email_obj.snippet,
            "body_html": _safe_email_html(html_body),
            "snippet": email_obj.snippet,
            "attachments": attachments,
            "category": category_name,
            "subcategory": subcategory_name,
            "classification_method": classification,
            **_email_state(email_obj),
        }})

    except Exception as exc:
        traceback.print_exc()
        # Gmail na mile to DB ka saved content dikhao
        if not email_obj.is_read:
            email_obj.is_read = True
            email_obj.save(update_fields=["is_read", "updated_at"])
        stored = email_obj.body_text or ""
        is_html = _looks_like_html(stored)
        return JsonResponse({"success": True, "email": {
            "id": email_obj.id,
            "gmail_message_id": email_obj.gmail_message_id,
            "thread_id": email_obj.thread_id,
            "sender": email_obj.sender,
            "receiver": email_obj.receiver,
            "cc": email_obj.cc,
            "bcc": "",
            "subject": email_obj.subject,
            "received_at": email_obj.received_at.isoformat() if email_obj.received_at else None,
            "body_text": _html_to_plain(stored) if is_html else (stored or email_obj.snippet),
            "body_html": _safe_email_html(stored) if is_html else "",
            "snippet": email_obj.snippet,
            "attachments": [],
            "category": category_name,
            "subcategory": subcategory_name,
            "classification_method": classification,
            "warning": "Gmail detail could not be refreshed: " + _gmail_error(exc),
            **_email_state(email_obj),
        }})


# ---------------------------------------------------------------------
# DOWNLOAD ATTACHMENT (single)  ->  DownloadedFile me save + file return
# ---------------------------------------------------------------------

@require_GET
def email_attachment_download(request, email_id, index):
    user, email_obj, error = _get_user_email(request, email_id)
    if error:
        return error
    try:
        service = _panel_gmail_service(user)
        message = service.users().messages().get(
            userId="me", id=email_obj.gmail_message_id, format="full"
        ).execute()
        attachment = next(
            (a for a in _collect_attachments(message.get("payload", {})) if a["index"] == index), None
        )
        if not attachment:
            return JsonResponse({"success": False, "message": "Attachment not found"}, status=404)

        content = _attachment_bytes(service, email_obj.gmail_message_id, attachment)
        _save_download(user, email_obj, attachment, content)

        return FileResponse(
            io.BytesIO(content),
            as_attachment=True,
            filename=os.path.basename(attachment["filename"]) or "attachment",
            content_type=attachment["mime_type"],
        )
    except Exception as exc:
        traceback.print_exc()
        return JsonResponse({"success": False, "message": _gmail_error(exc)}, status=502)


# ---------------------------------------------------------------------
# DOWNLOAD ALL ATTACHMENTS (zip)  ->  har file DownloadedFile me save
# ---------------------------------------------------------------------

@require_GET
def email_attachments_zip(request, email_id):
    user, email_obj, error = _get_user_email(request, email_id)
    if error:
        return error
    try:
        service = _panel_gmail_service(user)
        message = service.users().messages().get(
            userId="me", id=email_obj.gmail_message_id, format="full"
        ).execute()
        attachments = _collect_attachments(message.get("payload", {}))
        if not attachments:
            return JsonResponse({"success": False, "message": "No attachments found"}, status=404)

        memory = io.BytesIO()
        used_names = set()
        with zipfile.ZipFile(memory, "w", zipfile.ZIP_DEFLATED) as archive:
            for attachment in attachments:
                content = _attachment_bytes(service, email_obj.gmail_message_id, attachment)
                _save_download(user, email_obj, attachment, content)

                name = os.path.basename(attachment["filename"]) or "attachment.bin"
                base, ext = os.path.splitext(name)
                counter = 1
                while name in used_names:
                    name = f"{base} ({counter}){ext}"
                    counter += 1
                used_names.add(name)
                archive.writestr(name, content)

        memory.seek(0)
        return FileResponse(
            memory, as_attachment=True,
            filename="mailmind_attachments.zip", content_type="application/zip",
        )
    except Exception as exc:
        traceback.print_exc()
        return JsonResponse({"success": False, "message": _gmail_error(exc)}, status=502)


# ---------------------------------------------------------------------
# PRINT  (panel me jo email dikh rahi hai wahi print hoti hai)
# ---------------------------------------------------------------------

@require_GET
def email_print_view(request, email_id):
    user, email_obj, error = _get_user_email(request, email_id)
    if error:
        return error

    esc = html_lib.escape
    subject = email_obj.subject or "No Subject"
    sender, receiver, cc = email_obj.sender, email_obj.receiver, email_obj.cc
    body_html, body_plain, attachments = "", "", []

    try:
        service = _panel_gmail_service(user)
        message = service.users().messages().get(
            userId="me", id=email_obj.gmail_message_id, format="full"
        ).execute()
        payload = message.get("payload", {})
        header_map = {str(h.get("name", "")).lower(): h.get("value", "") for h in payload.get("headers", [])}
        subject = header_map.get("subject") or subject
        sender = header_map.get("from") or sender
        receiver = header_map.get("to") or receiver
        cc = header_map.get("cc", cc)
        body_plain, body_html, attachments = _gmail_body_parts(payload)
    except Exception:
        stored = email_obj.body_text or ""
        if _looks_like_html(stored):
            body_html = stored
        else:
            body_plain = stored or email_obj.snippet

    when = email_obj.received_at.strftime("%d %b %Y, %H:%M") if email_obj.received_at else ""
    category = " / ".join(x for x in [
        email_obj.category.name if email_obj.category else "",
        email_obj.subcategory.name if email_obj.subcategory else "",
    ] if x)

    rows = [("From", sender), ("To", receiver)]
    if cc:
        rows.append(("CC", cc))
    rows.append(("Date", when))
    if category:
        rows.append(("Category", category))
    if attachments:
        rows.append(("Attachments", ", ".join(a["filename"] for a in attachments)))
    meta = "".join("<tr><th>" + esc(k) + "</th><td>" + esc(v or "-") + "</td></tr>" for k, v in rows)

    if body_html:
        body_block = (
            '<iframe id="b" sandbox="allow-same-origin" srcdoc="'
            + esc('<base target="_blank"><style>body{font-family:Arial,sans-serif;font-size:14px;margin:0}img{max-width:100%;height:auto}</style>'
                  + _safe_email_html(body_html), quote=True)
            + '"></iframe>'
        )
    else:
        body_block = '<pre>' + esc(body_plain or "No email body available.") + "</pre>"

    page = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>" + esc(subject) + "</title>"
        "<style>body{font-family:Arial,sans-serif;margin:24px;color:#111}"
        "h1{font-size:20px;margin:0 0 4px}small{color:#666}"
        "table{border-collapse:collapse;margin:14px 0;width:100%}"
        "th{text-align:left;width:110px;color:#555;font-size:12px;padding:4px 8px 4px 0;vertical-align:top}"
        "td{font-size:13px;padding:4px 0;word-break:break-word}"
        "hr{border:0;border-top:1px solid #ccc;margin:14px 0}"
        "pre{white-space:pre-wrap;word-wrap:break-word;font-family:inherit;font-size:14px;line-height:1.6}"
        "iframe{width:100%;border:0;min-height:200px}</style></head><body>"
        "<small>MailMind AI</small><h1>" + esc(subject) + "</h1><table>" + meta + "</table><hr>"
        + body_block +
        "<script>(function(){var f=document.getElementById('b');"
        "function go(){if(f){try{f.style.height=(f.contentDocument.documentElement.scrollHeight+20)+'px';}catch(e){}}"
        "setTimeout(function(){window.print();},300);}"
        "if(f){f.addEventListener('load',go);}else{go();}})();</script></body></html>"
    )
    return HttpResponse(page)


# ---------------------------------------------------------------------
# COMPOSE (reply / forward / draft)
# ---------------------------------------------------------------------

def _attach_bytes(msg, filename, mime, data):
    maintype, _, subtype = (mime or "application/octet-stream").partition("/")
    part = MIMEBase(maintype or "application", subtype or "octet-stream")
    part.set_payload(data)
    encoders.encode_base64(part)
    part.add_header("Content-Disposition", "attachment", filename=("utf-8", "", filename))
    msg.attach(part)


def _build_composed_message(service, email_obj, body_text, mode, uploaded_files, forward_to=""):
    if mode == "forward":
        original = service.users().messages().get(
            userId="me", id=email_obj.gmail_message_id, format="full"
        ).execute()
    else:
        original = service.users().messages().get(
            userId="me", id=email_obj.gmail_message_id, format="metadata",
            metadataHeaders=["From", "To", "Subject", "Message-ID", "Reply-To"]
        ).execute()

    headers = {
        str(h.get("name", "")).lower(): h.get("value", "")
        for h in original.get("payload", {}).get("headers", [])
    }
    subject = headers.get("subject") or email_obj.subject or "No Subject"

    msg = MIMEMultipart("mixed")
    if mode == "forward":
        msg["To"] = forward_to.strip()
        msg["Subject"] = Header(subject if subject.lower().startswith("fwd:") else "Fwd: " + subject, "utf-8")
    else:
        msg["To"] = headers.get("reply-to") or headers.get("from") or email_obj.sender
        msg["Subject"] = Header(subject if subject.lower().startswith("re:") else "Re: " + subject, "utf-8")
        if headers.get("message-id"):
            msg["In-Reply-To"] = headers["message-id"]
            msg["References"] = headers["message-id"]

    msg.attach(MIMEText(body_text, "plain", "utf-8"))

    # Forward me original attachments bhi jaati hain
    if mode == "forward":
        for attachment in _collect_attachments(original.get("payload", {})):
            try:
                data = _attachment_bytes(service, email_obj.gmail_message_id, attachment)
                _attach_bytes(msg, attachment["filename"], attachment["mime_type"], data)
            except Exception as error:
                print("FORWARD ATTACHMENT ERROR:", str(error))

    for uploaded in uploaded_files:
        _attach_bytes(msg, uploaded.name, uploaded.content_type, uploaded.read())

    return msg


def _raw(msg):
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


# ---------------------------------------------------------------------
# ALL ACTIONS: star / read / important / archive / delete / set-category /
#              draft / send / forward
# ---------------------------------------------------------------------

@require_POST
def email_action_api(request, email_id):
    user, email_obj, error = _get_user_email(request, email_id)
    if error:
        return error

    action = (request.POST.get("action") or "").strip().lower()
    gmail_id = email_obj.gmail_message_id

    # ---------- CATEGORIES CUSTOMIZE (sirf DB) ----------
    if action == "set-category":
        try:
            new_category = (request.POST.get("new_category_name") or "").strip()
            new_sub = (request.POST.get("new_subcategory_name") or "").strip()
            category_id = request.POST.get("category_id")
            sub_id = request.POST.get("subcategory_id")

            if len(new_category) > 150 or len(new_sub) > 150:
                return JsonResponse({"success": False, "message": "Name is too long"}, status=400)

            if new_category:
                category = EmailCategory.objects.filter(name__iexact=new_category).first()
                if not category:
                    category = EmailCategory.objects.create(
                        name=new_category, icon="📁", is_active=True,
                        description="Custom category created from MailMind AI",
                    )
            else:
                category = EmailCategory.objects.filter(id=category_id, is_active=True).first()
                if not category:
                    return JsonResponse({"success": False, "message": "Invalid category"}, status=404)

            subcategory = None
            if new_sub:
                subcategory = EmailSubCategory.objects.filter(category=category, name__iexact=new_sub).first()
                if not subcategory:
                    subcategory = EmailSubCategory.objects.create(category=category, name=new_sub)
            elif sub_id:
                subcategory = EmailSubCategory.objects.filter(id=sub_id, category=category).first()
                if not subcategory:
                    return JsonResponse({"success": False, "message": "Invalid subcategory"}, status=404)

            email_obj.category = category
            email_obj.subcategory = subcategory
            email_obj.is_manual_category = True
            # "classified" rakha hai taaki Categorized Emails page me turant dikhe
            email_obj.classification_status = "classified"
            email_obj.save()

            return JsonResponse({
                "success": True,
                "message": "Category updated",
                "category": category.name,
                "subcategory": subcategory.name if subcategory else "",
                "state": _email_state(email_obj),
            })
        except Exception as exc:
            traceback.print_exc()
            return JsonResponse({"success": False, "message": str(exc)}, status=500)

    try:
        service = _panel_gmail_service(user)

        def modify(add=None, remove=None):
            service.users().messages().modify(
                userId="me", id=gmail_id,
                body={"addLabelIds": add or [], "removeLabelIds": remove or []},
            ).execute()

        # ---------- STAR ----------
        if action == "star":
            new_value = not email_obj.is_starred
            modify(add=["STARRED"] if new_value else None, remove=None if new_value else ["STARRED"])
            email_obj.is_starred = new_value
            email_obj.save(update_fields=["is_starred", "updated_at"])
            message = "Starred" if new_value else "Star removed"

        # ---------- MARK READ / UNREAD ----------
        elif action == "read":
            new_value = not email_obj.is_read
            modify(add=None if new_value else ["UNREAD"], remove=["UNREAD"] if new_value else None)
            email_obj.is_read = new_value
            email_obj.save(update_fields=["is_read", "updated_at"])
            message = "Marked as read" if new_value else "Marked as unread"

        # ---------- MARK IMPORTANT ----------
        elif action == "important":
            new_value = not bool(email_obj.is_important or email_obj.ai_is_important)
            modify(add=["IMPORTANT"] if new_value else None, remove=None if new_value else ["IMPORTANT"])
            email_obj.is_important = new_value
            if not new_value:
                email_obj.ai_is_important = False
            email_obj.save(update_fields=["is_important", "ai_is_important", "updated_at"])
            message = "Marked important" if new_value else "Importance removed"

        # ---------- ARCHIVE / UNARCHIVE ----------
        elif action == "archive":
            new_value = not email_obj.is_archived
            modify(add=None if new_value else ["INBOX"], remove=["INBOX"] if new_value else None)
            email_obj.is_archived = new_value
            email_obj.save(update_fields=["is_archived", "updated_at"])
            message = "Email archived" if new_value else "Moved back to inbox"

        # ---------- DELETE: Gmail Trash me + app se hat jati hai ----------
        elif action == "delete":
            service.users().messages().trash(userId="me", id=gmail_id).execute()
            email_obj.delete()   # DownloadedFile.email SET_NULL hai, isliye downloaded files bachi rehti hain
            return JsonResponse({"success": True, "message": "Moved to Gmail Trash"})

        # ---------- SAVE DRAFT ----------
        elif action == "draft":
            reply = (request.POST.get("reply") or "").strip()
            mode = "forward" if (request.POST.get("mode") or "").strip() == "forward" else "reply"
            msg = _build_composed_message(
                service, email_obj, reply, mode,
                request.FILES.getlist("attachments"), request.POST.get("to", "")
            )
            draft_message = {"raw": _raw(msg)}
            if mode == "reply" and email_obj.thread_id:
                draft_message["threadId"] = email_obj.thread_id
            draft = service.users().drafts().create(userId="me", body={"message": draft_message}).execute()
            return JsonResponse({"success": True, "message": "Draft saved in Gmail", "draft_id": draft.get("id")})

        # ---------- SEND REPLY / FORWARD ----------
        elif action in {"send", "forward"}:
            reply = (request.POST.get("reply") or "").strip()
            if not reply:
                return JsonResponse({"success": False, "message": "Message cannot be empty"}, status=400)

            forward_to = (request.POST.get("to") or "").strip()
            if action == "forward" and "@" not in forward_to:
                return JsonResponse(
                    {"success": False, "message": "Enter a valid recipient email address to forward"}, status=400
                )

            msg = _build_composed_message(
                service, email_obj, reply,
                "forward" if action == "forward" else "reply",
                request.FILES.getlist("attachments"), forward_to
            )
            body = {"raw": _raw(msg)}
            if action == "send" and email_obj.thread_id:
                body["threadId"] = email_obj.thread_id
            sent = service.users().messages().send(userId="me", body=body).execute()
            return JsonResponse({
                "success": True,
                "message": "Email forwarded successfully" if action == "forward" else "Reply sent successfully",
                "message_id": sent.get("id"),
            })

        else:
            return JsonResponse({"success": False, "message": "Unsupported action"}, status=400)

        return JsonResponse({"success": True, "message": message, "state": _email_state(email_obj)})

    except Exception as exc:
        traceback.print_exc()
        return JsonResponse({"success": False, "message": _gmail_error(exc)}, status=502)


# ---------------------------------------------------------------------
# AI REPLY  (Groq)  -  panel me khuli email ka content Groq ko jata hai,
# reply generate hoke composer me aati hai, user check karke Send dabata hai.
# Key .env se: GROQ_API_KEY
# ---------------------------------------------------------------------

@require_POST
def email_ai_reply_api(request, email_id):
    user, email_obj, error = _get_user_email(request, email_id)
    if error:
        return error

    api_key = getattr(settings, "GROQ_API_KEY", "") or os.environ.get("GROQ_API_KEY", "")
    if not api_key:
        return JsonResponse(
            {"success": False, "message": "GROQ_API_KEY not found. Add it in .env and restart the server."},
            status=500,
        )

    try:
        # Latest body Gmail se; na mile to DB se
        plain, html_body = "", ""
        try:
            service = _panel_gmail_service(user)
            message = service.users().messages().get(
                userId="me", id=email_obj.gmail_message_id, format="full"
            ).execute()
            plain, html_body, _ = _gmail_body_parts(message.get("payload", {}))
        except Exception as gmail_error:
            print("AI REPLY GMAIL FETCH ERROR:", str(gmail_error))

        stored = email_obj.body_text or ""
        content = (
            plain
            or (_html_to_plain(html_body) if html_body else "")
            or (_html_to_plain(stored) if _looks_like_html(stored) else stored)
            or email_obj.snippet
            or ""
        )

        prompt = (
            "Write a professional, concise and polite email reply to the email below. "
            "Reply in the same language as the email. Do not invent facts, dates or commitments. "
            "Do not include a subject line. Return only the reply text.\n\n"
            f"From: {email_obj.sender}\n"
            f"Subject: {email_obj.subject}\n"
            f"Email:\n{content[:10000]}"
        )

        import requests as http_requests

        # NOTE: llama-3.3-70b-versatile Groq ne 16 Aug 2026 ko band kar diya hai,
        # isliye default openai/gpt-oss-120b hai. Model badalna ho to .env me GROQ_EMAIL_MODEL likho.
        model = (
            getattr(settings, "GROQ_EMAIL_MODEL", "")
            or os.environ.get("GROQ_EMAIL_MODEL", "")
            or "openai/gpt-oss-120b"
        ).strip()

        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.35,
            "max_tokens": 2000,
        }
        if model.startswith("openai/gpt-oss"):
            payload["reasoning_effort"] = "low"   # kam thinking = tez reply, token kam kharch

        response = http_requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"},
            json=payload,
            timeout=60,
        )
        if response.status_code != 200:
            print("GROQ ERROR:", response.status_code, response.text[:500])   # terminal me poora error dikhega
            try:
                detail = response.json().get("error", {}).get("message", "") or response.text[:300]
            except Exception:
                detail = response.text[:300]
            return JsonResponse(
                {"success": False, "message": f"Groq error ({response.status_code}) with model '{model}': {detail}"},
                status=502,
            )

        draft = (
            response.json().get("choices", [{}])[0].get("message", {}).get("content", "") or ""
        ).strip()
        if not draft:
            return JsonResponse({"success": False, "message": "Groq returned an empty reply"}, status=502)

        return JsonResponse({"success": True, "reply": draft, "message": "Reply generated. Review it, then press Send."})

    except Exception as exc:
        traceback.print_exc()
        return JsonResponse({"success": False, "message": _gmail_error(exc)}, status=502)


# ---------------------------------------------------------------------
# USER KI APNI DOWNLOADED FILES  (sirf owner dekh/download kar sakta hai)
# ---------------------------------------------------------------------

@require_GET
def downloads_api(request):
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    files = DownloadedFile.objects.filter(user=user).select_related("email")
    return JsonResponse({"success": True, "count": files.count(), "files": [{
        "id": f.id,
        "filename": f.filename,
        "mime_type": f.mime_type,
        "size": f.file_size,
        "email_id": f.email_id,
        "email_subject": (f.email.subject if f.email else "") or "",
        "downloaded_at": f.downloaded_at.isoformat(),
        "url": f"/downloads/{f.id}/file/",
    } for f in files]})


@require_GET
def download_file(request, file_id):
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    # user=user filter: dusre user ki file kabhi nahi milegi
    record = DownloadedFile.objects.filter(id=file_id, user=user).first()
    if not record or not record.file:
        return JsonResponse({"success": False, "message": "File not found"}, status=404)

    try:
        return FileResponse(
            record.file.open("rb"), as_attachment=True,
            filename=record.filename,
            content_type=record.mime_type or "application/octet-stream",
        )
    except FileNotFoundError:
        return JsonResponse({"success": False, "message": "File is missing from storage"}, status=404)
    
#==================================classifction===========================================================## =====================================================================
# CLASSIFICATION PAGE  (views.py ke NEECHE paste karo)
#
# Imports (agar pehle se nahi hain):
#     from django.views.decorators.csrf import ensure_csrf_cookie
#     from django.views.decorators.http import require_GET, require_POST
#     from django.http import HttpResponse, JsonResponse
#     from django.db.models import Count, Q
#     from django.utils import timezone
#
# Ye views _categorized_user helper use karte hain jo views.py me pehle se hai.
# =====================================================================


def _classification_counts(user):
    counts = Email.objects.filter(user=user).order_by().aggregate(
        total=Count("id"),
        classified=Count("id", filter=Q(classification_status="classified")),
        user_classified=Count("id", filter=Q(classification_status="user_classified")),
        unclassified=Count("id", filter=Q(classification_status="unclassified")),
        pending=Count("id", filter=Q(classification_status="pending")),
        processing=Count("id", filter=Q(classification_status="processing")),
        failed=Count("id", filter=Q(classification_status="failed")),
    )
    return counts


def _start_classification(user, include_unclassified=True):
    """Celery task queue karta hai. Return: queued / already_running / already_queued / error"""
    from .classification import progress
    from .classification.tasks import classify_user_emails_task

    if progress.is_running(user.id):
        return "already_running"
    if progress.is_queued(user.id):
        return "already_queued"

    progress.set_state(
        user.id,
        status="queued",
        queued_at=progress.now_iso(),
        mode="all" if include_unclassified else "new",
        processed=0,
        total=0,
        classified=0,
        unclassified=0,
        failed=0,
        finished_at=None,
        message="",
    )

    try:
        classify_user_emails_task.delay(user.id, include_unclassified)
    except Exception as exc:   # Redis / broker band
        progress.set_state(
            user.id,
            status="failed",
            message="Could not reach Celery/Redis: " + str(exc)[:200],
            finished_at=progress.now_iso(),
        )
        return "error"

    return "queued"


@ensure_csrf_cookie
@require_GET
def classification_page(request):
    """Dashboard ke andar load hone wala Classification page (HTML fragment)."""
    user = _categorized_user(request)
    if not user:
        return HttpResponse("Login required", status=401)
    return render(request, "emails/classification.html", {"user": user})


@require_GET
def classification_status_api(request):
    """
    Counts + percentage + run status.
    ?auto=1  ->  agar classify hone wali emails hain aur kuch chal nahi raha, to apne aap start kar deta hai.
    """
    from .classification import progress

    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    counts = _classification_counts(user)
    state = progress.get_state(user.id)
    running = progress.is_running(user.id)

    status = state.get("status") or "idle"
    if status == "running" and not running:
        status = "stalled"                      # task beech me mar gaya (lock expire ho gaya)
    if status == "queued" and not progress.is_queued(user.id) and not running:
        status = "stalled"                      # bahut der se queued: worker band lagta hai

    auto_started = None
    if request.GET.get("auto") == "1" and status not in ("running", "queued"):
        retry_work = counts["unclassified"] + counts["failed"]
        since_finish = progress.seconds_since(state.get("finished_at"))
        recently_finished = since_finish is not None and since_finish < 600   # 10 min

        if counts["pending"] > 0 or (retry_work > 0 and not recently_finished):
            include_all = retry_work > 0 and not recently_finished
            auto_started = _start_classification(user, include_unclassified=include_all)
            state = progress.get_state(user.id)
            status = state.get("status") or status

    total = counts["total"]
    done = counts["classified"] + counts["user_classified"]
    coverage = round(done / total * 100, 1) if total else 100.0

    run_total = state.get("total") or 0
    processed = state.get("processed") or 0
    if status == "completed":
        run_percent = 100.0
    elif run_total:
        run_percent = round(min(processed / run_total, 1) * 100, 1)
    else:
        run_percent = 0.0

    elapsed = progress.seconds_since(state.get("started_at")) if status == "running" else None
    rate_per_min = None
    eta_seconds = None
    if elapsed and elapsed > 5 and processed:
        rate_per_min = round(processed / elapsed * 60, 1)
        remaining = max(run_total - processed, 0)
        eta_seconds = int(remaining / (processed / elapsed)) if processed else None

    return JsonResponse({
        "success": True,
        "counts": counts,
        "coverage_percent": coverage,
        "auto_started": auto_started,
        "run": {
            "status": status,
            "mode": state.get("mode"),
            "percent": run_percent,
            "processed": processed,
            "total": run_total,
            "classified": state.get("classified", 0),
            "unclassified": state.get("unclassified", 0),
            "failed": state.get("failed", 0),
            "started_at": state.get("started_at"),
            "finished_at": state.get("finished_at"),
            "message": state.get("message", ""),
            "ai_unavailable": bool(state.get("ai_unavailable")),
            "queued_seconds": progress.seconds_since(state.get("queued_at")) if status == "queued" else None,
            "rate_per_min": rate_per_min,
            "eta_seconds": eta_seconds,
        },
    })


@require_POST
def classification_start_api(request):
    """'Classify all unclassified emails' button."""
    user = _categorized_user(request)
    if not user:
        return JsonResponse({"success": False, "message": "Login required"}, status=401)

    include_unclassified = request.POST.get("include_unclassified", "1") != "0"
    result = _start_classification(user, include_unclassified=include_unclassified)

    messages = {
        "queued": "Classification started.",
        "already_running": "Classification is already running.",
        "already_queued": "Classification is already queued.",
        "error": "Could not start: Celery/Redis is not reachable.",
    }
    return JsonResponse(
        {"success": result != "error", "result": result, "message": messages[result]},
        status=200 if result != "error" else 503,
    )