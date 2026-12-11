import re
from email.utils import parseaddr


def clean_text(value):
    """Normalize text safely."""
    if value is None:
        return ""

    if isinstance(value, (list, tuple)):
        value = " ".join(str(x) for x in value)

    value = str(value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\s+", " ", value)

    return value.strip()


def parse_email_address(value):
    name, address = parseaddr(clean_text(value))

    return {
        "name": name.strip(),
        "email": address.lower().strip(),
        "domain": (
            address.split("@")[-1].lower()
            if "@" in address else ""
        )
    }



def normalize_email(data):
    """
    Accepts:
    - Django Email model instance
    - Dictionary containing Gmail email data

    MailMind AI priority is independent of Gmail labels
    and legacy is_important field.
    """

    if not isinstance(data, dict):
        data = {
            "sender": getattr(data, "sender", ""),
            "receiver": getattr(data, "receiver", ""),
            "cc": getattr(data, "cc", ""),
            "subject": getattr(data, "subject", ""),
            "snippet": getattr(data, "snippet", ""),
            "body_text": getattr(data, "body_text", ""),
            "gmail_labels": getattr(data, "gmail_labels", []),
            "is_read": getattr(data, "is_read", False),
        }

    sender = parse_email_address(data.get("sender", ""))

    labels = data.get("gmail_labels", [])
    if not isinstance(labels, list):
        labels = [labels]

    attachments = data.get("attachments", [])
    if not isinstance(attachments, list):
        attachments = []

    attachment_names = []

    for attachment in attachments:
        if isinstance(attachment, dict):
            attachment_names.append(
                clean_text(attachment.get("filename", ""))
            )
        else:
            attachment_names.append(clean_text(attachment))

    normalized = {
        "sender": clean_text(data.get("sender")),
        "sender_name": sender["name"],
        "sender_email": sender["email"],
        "sender_domain": sender["domain"],
        "receiver": clean_text(data.get("receiver")),
        "cc": clean_text(data.get("cc")),
        "subject": clean_text(data.get("subject")),
        "snippet": clean_text(data.get("snippet")),
        "body_text": clean_text(data.get("body_text")),
        "gmail_labels": [
            clean_text(x).lower() for x in labels if clean_text(x)
        ],
        "attachments": attachments,
        "attachment_names": attachment_names,
        "is_read": bool(data.get("is_read", False)),
    }

    normalized["search_text"] = " ".join([
        normalized["sender"],
        normalized["receiver"],
        normalized["cc"],
        normalized["subject"],
        normalized["snippet"],
        normalized["body_text"],
        " ".join(normalized["attachment_names"]),
    ]).lower()

    return normalized
