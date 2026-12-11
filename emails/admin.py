from django.contrib import admin

# Register your models here.

from django.contrib import admin
from .models import EmailCategory, EmailSubCategory, Email


class EmailSubCategoryInline(admin.TabularInline):
    model = EmailSubCategory
    extra = 0


@admin.register(EmailCategory)
class EmailCategoryAdmin(admin.ModelAdmin):
    list_display = ("id", "icon", "name", "is_active")
    search_fields = ("name",)
    list_filter = ("is_active",)
    inlines = [EmailSubCategoryInline]


@admin.register(EmailSubCategory)
class EmailSubCategoryAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "category")
    search_fields = ("name", "category__name")
    list_filter = ("category",)


@admin.register(Email)
class EmailAdmin(admin.ModelAdmin):
    list_display = (
        "id", "user", "sender", "subject",
        "category", "subcategory",
        "classification_status", "is_read"
    )
    search_fields = ("sender", "subject", "gmail_message_id")
    list_filter = (
        "classification_status", "category",
        "is_read", "is_important", "is_urgent"
    )
