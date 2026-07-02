"""Gemeinsame PII-Logik auf Basis von Azure AI Language.

Bietet Spracherkennung, PII-Erkennung und die Filter-Entscheidung ("schwärzen?").
Authentifizierung via Microsoft Entra ID (DefaultAzureCredential) – keine Schlüssel.
"""

import os

from azure.ai.textanalytics import TextAnalyticsClient
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

load_dotenv()
ENDPOINT = os.environ["LANGUAGE_ENDPOINT"]
MAX = 5000  # max. Zeichen pro Anfrage an Azure AI Language

client = TextAnalyticsClient(ENDPOINT, DefaultAzureCredential())


def detect_lang(text: str) -> str:
    """Sprache des Texts erkennen (ISO-6391); Fallback 'de'."""
    try:
        r = client.detect_language(documents=[text[:5000] or "x"])[0]
        return getattr(r.primary_language, "iso6391_name", "de") or "de"
    except Exception:
        return "de"


def detect_pii(text: str, lang: str, phi: bool):
    """PII-Entitäten erkennen; phi=True aktiviert den Gesundheitsdaten-Modus."""
    try:
        r = client.recognize_pii_entities(
            [{"id": "1", "language": lang, "text": text}],
            domain_filter="phi" if phi else None,
        )[0]
        return [] if r.is_error else r.entities
    except Exception:
        return []


def should_redact(e, opts) -> bool:
    """Standard-Entscheidung, ob eine Entität geschwärzt werden soll."""
    if e.confidence_score < opts["min_score"]:
        return False
    low = e.text.lower()
    if any(term and term in low for term in opts["allow"]):
        return False
    return opts["all_others"] or e.category in opts["cats"]
