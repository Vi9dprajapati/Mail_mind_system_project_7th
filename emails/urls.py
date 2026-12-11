from django.urls import path
from . import views

urlpatterns = [
    path("", views.landing_page, name="landing"),
    path("dashboard/", views.dashboard, name="dashboard"),

    # Google OAuth
    path("google/login/", views.google_login, name="google_login"),
    path("google/callback/", views.google_callback, name="google_callback"),

    # Categorized Emails Page
    path(
        "categorized-emails/",
        views.categorized_emails,
        name="categorized_emails"
    ),

    # Starred Emails: page (dashboard me load hota hai) + JSON API
    path(
        "starred_emails/",
        views.starred_emails_page,
        name="starred_emails"
    ),
    path(
        "starred-emails/data/",
        views.starred_emails_api,
        name="starred_emails_api"
    ),

    # Email Viewer
    path(
        "email/<int:email_id>/",
        views.email_detail,
        name="email_detail"
    ),

    # Dashboard Email List API
    path(
        "email-list/",
        views.email_list_api,
        name="email_list_api"
    ),

    # Category Emails API
    path(
        "category-emails/",
        views.category_emails_api,
        name="category_emails_api"
    ),

    # Category Subcategories API
    path(
        "category-subcategories/",
        views.category_subcategories_api,
        name="category_subcategories_api"
    ),

    # Create Category API
    path(
        "create-email-category/",
        views.create_email_category,
        name="create_email_category"
    ),

    # Email actions (star, read, important, archive, delete, reply, forward ...)
    path(
        "email/<int:email_id>/action/",
        views.email_action_api,
        name="email_action_api"
    ),
      # Important Emails page (dashboard sidebar ke purane link /dashboard/pages/important.html par hi khulega)
    path("dashboard/pages/important.html", views.important_emails_page, name="important_emails"),

    # Important Emails JSON API + unmark
    path("important-emails/data/", views.important_emails_api, name="important_emails_api"),
    path("email/<int:email_id>/unimportant/", views.important_unmark_api, name="important_unmark_api"),
    path("dashboard/pages/urgent.html", views.urgent_emails_page, name="urgent_emails"),

    # Urgent Emails JSON API + remove-urgent
    path("urgent-emails/data/", views.urgent_emails_api, name="urgent_emails_api"),
    path("email/<int:email_id>/not-urgent/", views.urgent_unmark_api, name="urgent_unmark_api"),
    path("dashboard/pages/unread.html", views.unread_emails_page, name="unread_emails"),

    # Unread JSON API + mark read (single / all)
    path("unread-emails/data/", views.unread_emails_api, name="unread_emails_api"),
    path("email/<int:email_id>/mark-read/", views.unread_mark_read_api, name="unread_mark_read_api"),
    path("unread-emails/mark-all-read/", views.unread_mark_all_read_api, name="unread_mark_all_read_api"),
    path("dashboard/pages/sent.html", views.sent_emails_page, name="sent_emails"),
        # ===== LOGOUT =====
    path("logout/",         views.logout_page,         name="logout"),
    path("logout/confirm/", views.logout_confirm_api,  name="logout_confirm_api"),


    # Sent Emails JSON API + Gmail se naye sent mails laana
    path("sent-emails/data/", views.sent_emails_api, name="sent_emails_api"),
    path("sent-emails/sync/", views.sent_sync_api, name="sent_sync_api"),
        # Drafts Emails page (dashboard ke andar load hota hai)
    path("dashboard/pages/drafts.html", views.drafts_emails_page, name="drafts_emails"),

    # Drafts Emails JSON API + Gmail sync + delete
    path("drafts-emails/data/", views.drafts_emails_api, name="drafts_emails_api"),
    path("drafts-emails/sync/", views.drafts_sync_api, name="drafts_sync_api"),
    path("email/<int:email_id>/delete-draft/", views.draft_delete_api, name="draft_delete_api"),
    
        # My Profile page (dashboard ke andar)
    path("dashboard/pages/profile.html", views.profile_page, name="profile_page"),
    path("profile/data/",   views.profile_data_api,   name="profile_data_api"),
    path("profile/update/", views.profile_update_api, name="profile_update_api"),
    
    
        # Logout (page + AJAX)
    path("logout/",         views.logout_page,         name="logout"),
    path("logout/confirm/", views.logout_confirm_api,  name="logout_confirm_api"),
     # Mail panel: AI Reply, Print, Download Attachments
    path("email/<int:email_id>/ai-reply/", views.email_ai_reply_api, name="email_ai_reply_api"),
    path("email/<int:email_id>/print/", views.email_print_view, name="email_print_view"),
    path("email/<int:email_id>/attachment/<int:index>/", views.email_attachment_download, name="email_attachment_download"),
    path("email/<int:email_id>/attachments/download/", views.email_attachments_zip, name="email_attachments_zip"),

    # User ki apni downloaded files
    path("downloads/", views.downloads_api, name="downloads_api"),
    path("downloads/<int:file_id>/file/", views.download_file, name="download_file"),
     # Classification page + live status + start
    path("classification/", views.classification_page, name="classification_page"),
    path("classification/status/", views.classification_status_api, name="classification_status_api"),
    path("classification/start/", views.classification_start_api, name="classification_start_api"),

]