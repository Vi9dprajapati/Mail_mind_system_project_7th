from django.db import models
from django.contrib.auth.models import User


class EmailCategory(models.Model):
    name = models.CharField(max_length=150, unique=True)
    icon = models.CharField(max_length=20, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class EmailSubCategory(models.Model):
    category = models.ForeignKey(
        EmailCategory,
        on_delete=models.CASCADE,
        related_name="subcategories"
    )
    name = models.CharField(max_length=150)

    class Meta:
        unique_together = ("category", "name")

    def __str__(self):
        return f"{self.category.name} - {self.name}"


class Email(models.Model):

    CLASSIFICATION_STATUS = [
        ("pending", "Pending"),
        ("processing", "Processing"),
        ("classified", "Classified"),
        ("unclassified", "Unclassified"),
        ("user_classified", "User Classified"),
        ("failed", "Failed"),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="emails"
    )

    gmail_message_id = models.CharField(max_length=255)
    thread_id = models.CharField(max_length=255, blank=True)

    # Original Gmail labels
    gmail_labels = models.JSONField(default=list, blank=True)

    sender = models.TextField(blank=True)
    receiver = models.TextField(blank=True)
    cc = models.TextField(blank=True)
    subject = models.TextField(blank=True)
    snippet = models.TextField(blank=True)
    body_text = models.TextField(blank=True)

    category = models.ForeignKey(
        EmailCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="emails"
    )

    subcategory = models.ForeignKey(
        EmailSubCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="emails"
    )

    classification_status = models.CharField(
        max_length=30,
        choices=CLASSIFICATION_STATUS,
        default="pending"
    )

    is_read = models.BooleanField(default=False)
    is_starred = models.BooleanField(default=False)

    # Existing field – पुराने code/data के लिए
    is_important = models.BooleanField(default=False)

    # New field – MailMind AI classification
    ai_is_important = models.BooleanField(default=False)

    # MailMind AI Urgent classification
    is_urgent = models.BooleanField(default=False)

    is_manual_category = models.BooleanField(default=False)
    is_custom = models.BooleanField(default=False)

    # NEW: Archive button ke liye
    is_archived = models.BooleanField(default=False)

    # NEW: list me 📎 dikhane ke liye
    has_attachment = models.BooleanField(default=False)

    received_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-received_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "gmail_message_id"],
                name="unique_user_gmail_message"
            )
        ]

    def __str__(self):
        return self.subject or self.gmail_message_id


class GoogleToken(models.Model):

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="google_token"
    )

    access_token = models.TextField(blank=True)
    refresh_token = models.TextField(blank=True)

    token_uri = models.URLField(blank=True)
    client_id = models.TextField(blank=True)
    client_secret = models.TextField(blank=True)

    scopes = models.TextField(blank=True)
    expiry = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Google Token - {self.user.email}"


class GmailSyncState(models.Model):

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="gmail_sync_state"
    )

    history_id = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    initial_sync_completed = models.BooleanField(default=False)

    sync_status = models.CharField(
        max_length=20,
        choices=[
            ("pending", "Pending"),
            ("running", "Running"),
            ("completed", "Completed"),
            ("failed", "Failed"),
        ],
        default="pending"
    )

    next_page_token = models.TextField(blank=True, null=True)

    total_messages = models.PositiveIntegerField(default=0)
    synced_messages = models.PositiveIntegerField(default=0)

    last_synced_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Gmail Sync - {self.user.email}"


def downloaded_file_path(instance, filename):
    return f"email_attachments/{instance.user_id}/{filename}"


class DownloadedFile(models.Model):
    """Har user ki apni downloaded attachments. Sirf owner hi dekh/download kar sakta hai."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="downloaded_files"
    )

    email = models.ForeignKey(
        Email,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="downloaded_files"
    )

    gmail_attachment_id = models.CharField(max_length=500, blank=True)
    filename = models.CharField(max_length=500)
    file = models.FileField(upload_to=downloaded_file_path, max_length=500)
    mime_type = models.CharField(max_length=255, blank=True)
    file_size = models.PositiveBigIntegerField(default=0)
    downloaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-downloaded_at"]

    def __str__(self):
        return f"{self.filename} - {self.user.username}"