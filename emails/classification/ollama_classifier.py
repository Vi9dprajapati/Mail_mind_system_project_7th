"""
Local Ollama se email classification (optional fallback).

Python rules kisi email ko match na karein tabhi ye chalta hai.
Do chhote steps me kaam hota hai (chhote local models ke liye zyada reliable):
    1) main category choose karo   (14 options)
    2) us category ki subcategory choose karo

Settings (settings.py / .env):
    OLLAMA_CLASSIFICATION_ENABLED = True
    OLLAMA_BASE_URL = "http://127.0.0.1:11434"
    OLLAMA_MODEL = "llama3.2:3b"      # `ollama list` me jo naam dikhe wahi likho
    OLLAMA_TIMEOUT = 180

OLLAMA_MODEL khali ho to ye module apne aap band rehta hai.
"""

import json
import logging

import requests
from django.conf import settings

from .master_categories import MASTER_CATEGORY_TREE

logger = logging.getLogger(__name__)

MIN_CONFIDENCE = 0.4


class OllamaUnavailable(Exception):
    """Ollama server band hai / model nahi mila / timeout."""


def _model():
    return str(getattr(settings, "OLLAMA_MODEL", "") or "").strip()


def ollama_enabled():
    return bool(getattr(settings, "OLLAMA_CLASSIFICATION_ENABLED", True)) and bool(_model())


def _base_url():
    return str(getattr(settings, "OLLAMA_BASE_URL", "http://127.0.0.1:11434")).rstrip("/")


def _timeout():
    return int(getattr(settings, "OLLAMA_TIMEOUT", 180))


def _chat_json(system_prompt, user_prompt):
    """Ollama ko call karke JSON dict wapas deta hai (ya None agar JSON galat ho)."""
    try:
        response = requests.post(
            _base_url() + "/api/chat",
            json={
                "model": _model(),
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "stream": False,
                "format": "json",
                "options": {"temperature": 0, "num_predict": 150},
            },
            timeout=_timeout(),
        )
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise OllamaUnavailable(str(exc))

    if response.status_code == 404:
        raise OllamaUnavailable(f"Model '{_model()}' not found in Ollama. Run: ollama pull {_model()}")
    if response.status_code != 200:
        raise OllamaUnavailable(f"Ollama HTTP {response.status_code}: {response.text[:200]}")

    content = (response.json().get("message") or {}).get("content", "")
    try:
        data = json.loads(content)
        return data if isinstance(data, dict) else None
    except (ValueError, TypeError):
        return None


def _match_name(value, names):
    """Model ke jawab ko valid naam se case-insensitive match karo."""
    value = str(value or "").strip().casefold()
    for name in names:
        if name.casefold() == value:
            return name
    return None


def _email_summary(normalized):
    body = (normalized.get("body_text") or "")[:1200]
    return (
        f"From: {normalized.get('sender', '')}\n"
        f"Subject: {normalized.get('subject', '')}\n"
        f"Preview: {normalized.get('snippet', '')}\n"
        f"Body: {body}"
    )


def classify_with_ollama(normalized):
    """
    Returns dict {category, subcategory, confidence, reason, method} ya None.
    Raises OllamaUnavailable jab Ollama chal hi nahi raha.
    """
    if not ollama_enabled():
        return None

    summary = _email_summary(normalized)
    category_names = [item["name"] for item in MASTER_CATEGORY_TREE]

    # ---- Step 1: main category ----
    first = _chat_json(
        "You classify emails into exactly one category. Reply only with JSON "
        '{"category": "<one of the allowed names>", "confidence": <number 0 to 1>}.',
        "Allowed categories:\n- " + "\n- ".join(category_names)
        + "\n\nEmail:\n" + summary,
    )
    if not first:
        return None

    category = _match_name(first.get("category"), category_names)
    try:
        confidence = float(first.get("confidence", 0.6))
    except (TypeError, ValueError):
        confidence = 0.6

    if not category or confidence < MIN_CONFIDENCE:
        return None

    # ---- Step 2: subcategory ----
    subs = next((item["subs"] for item in MASTER_CATEGORY_TREE if item["name"] == category), [])
    subcategory = None

    if subs:
        second = _chat_json(
            "You choose the best subcategory for an email. Reply only with JSON "
            '{"subcategory": "<one of the allowed names>"}.',
            f"Category: {category}\nAllowed subcategories:\n- " + "\n- ".join(subs)
            + "\n\nEmail:\n" + summary,
        )
        if second:
            subcategory = _match_name(second.get("subcategory"), subs)

        if not subcategory:
            # model galat naam de to us category ki "Other ..." subcategory
            subcategory = next((s for s in subs if s.casefold().startswith("other")), None)

    return {
        "category": category,
        "subcategory": subcategory,
        "confidence": round(min(max(confidence, 0.0), 1.0), 2),
        "reason": f"Classified by local Ollama model ({_model()}).",
        "method": "ollama",
    }