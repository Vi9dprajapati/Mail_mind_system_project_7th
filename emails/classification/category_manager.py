from django.db import transaction

from ..models import EmailCategory, EmailSubCategory
from .master_categories import MASTER_CATEGORY_TREE


# Important is a dashboard filter, not a primary topic category.
EXCLUDED_PRIMARY_CATEGORIES = {"Important"}


@transaction.atomic
def sync_master_categories():
    """
    Merge master category tree into existing database.
    Existing category IDs are preserved.
    """

    result = {
        "categories_created": 0,
        "subcategories_created": 0,
        "categories_existing": 0,
        "subcategories_existing": 0,
    }

    for item in MASTER_CATEGORY_TREE:

        category_name = item["name"]

        if category_name in EXCLUDED_PRIMARY_CATEGORIES:
            continue

        category, created = EmailCategory.objects.get_or_create(
            name=category_name,
            defaults={
                "icon": item.get("icon", ""),
                "description": "",
                "is_active": True,
            }
        )

        if created:
            result["categories_created"] += 1
        else:
            result["categories_existing"] += 1

            # Update missing icon only; don't overwrite user data.
            if not category.icon and item.get("icon"):
                category.icon = item["icon"]
                category.save(update_fields=["icon"])

        for sub_name in item.get("subs", []):

            subcategory, sub_created = (
                EmailSubCategory.objects.get_or_create(
                    category=category,
                    name=sub_name
                )
            )

            if sub_created:
                result["subcategories_created"] += 1
            else:
                result["subcategories_existing"] += 1

    return result


def get_category_objects(category_name, subcategory_name):
    """
    Return existing category and subcategory.
    Does not create unknown categories during classification.
    """

    if not category_name or category_name in EXCLUDED_PRIMARY_CATEGORIES:
        return None, None

    try:
        category = EmailCategory.objects.get(
            name=category_name,
            is_active=True
        )
    except EmailCategory.DoesNotExist:
        return None, None

    subcategory = None

    if subcategory_name:
        try:
            subcategory = EmailSubCategory.objects.get(
                category=category,
                name=subcategory_name
            )
        except EmailSubCategory.DoesNotExist:
            return None, None

    return category, subcategory