"""Web-App zum Prüfen und Schwärzen personenbezogener Daten (PII) in PDFs und Bildern.

Zwei-Schritt-Ablauf (der Nutzer behält die Kontrolle):
  1. POST /analyze  – erkennt alle PII-Treffer OHNE zu schwärzen und liefert sie
     als Liste (mit Vorauswahl-Flag) zurück. Die Datei + Trefferboxen werden
     serverseitig unter einer analysis_id zwischengespeichert.
  2. POST /apply    – schwärzt nur die vom Nutzer bestätigten Treffer.

Textquelle je Dateityp:
  • PDF   – PyMuPDF liest Text + Wort-Koordinaten direkt aus der Datei.
  • Bild  – Azure AI Content Understanding (prebuilt-read) macht OCR.
Die PII-Erkennung (Azure AI Language) und die Schwärz-Logik sind für beide gleich
und werden aus pii.py wiederverwendet.

Authentifizierung: Microsoft Entra ID (DefaultAzureCredential) – lokal via 'az login',
in Azure via Managed Identity. Es werden keine Schlüssel verwendet.
"""

import base64
import os
import re
import time
import uuid
from io import BytesIO

import fitz  # PyMuPDF
import requests
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageDraw
from pydantic import BaseModel

from pii import MAX, detect_lang, detect_pii, should_redact  # PII-Logik wiederverwenden

load_dotenv()
CU_ENDPOINT = os.environ.get("CONTENT_UNDERSTANDING_ENDPOINT", "").rstrip("/")
CU_API = "2025-11-01"  # Content-Understanding-API-Version
IMG_EXT = {"png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp"}

app = FastAPI(title="PDF & Bilder – Analyse & Schwärzen")
_cred = DefaultAzureCredential()
# In-Memory-Zwischenspeicher der Analysen (nur lokal, pro Prozess).
# analysis_id -> {"kind": "pdf"|"img", "data": bytes, "candidates": [...]}
ANALYSES: dict = {}


# ---------- Content Understanding OCR (nur für Bilder) ----------
def _token() -> str:
    return _cred.get_token("https://cognitiveservices.azure.com/.default").token


def _parse_source(src: str):
    # Content Understanding kodiert die Wort-Position als "D(seite,x1,y1,x2,y2,...)".
    # Für Bilder sind die Koordinaten Pixel und entsprechen direkt dem Bild.
    m = re.match(r"D\(([^)]*)\)", src or "")
    if not m:
        return None
    nums = [float(x) for x in m.group(1).split(",")]
    xs, ys = nums[1::2], nums[2::2]
    return [min(xs), min(ys), max(xs), max(ys)]


def cu_ocr(data: bytes):
    """OCR via Content Understanding (prebuilt-read).

    Asynchroner Aufruf: POST analyzeBinary -> Operation-Location pollen bis 'Succeeded'.
    Rückgabe: [(wort, [x0,y0,x1,y1], seite)].
    """
    if not CU_ENDPOINT:
        raise HTTPException(400, "CONTENT_UNDERSTANDING_ENDPOINT ist nicht gesetzt.")
    tok = _token()
    url = f"{CU_ENDPOINT}/contentunderstanding/analyzers/prebuilt-read:analyzeBinary?api-version={CU_API}"
    r = requests.post(
        url,
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/octet-stream"},
        data=data,
        timeout=60,
    )
    if r.status_code >= 300:
        raise HTTPException(502, f"Content Understanding Fehler {r.status_code}: {r.text[:300]}")
    op = r.headers["Operation-Location"]
    result = None
    for _ in range(60):
        time.sleep(1)
        j = requests.get(op, headers={"Authorization": f"Bearer {tok}"}, timeout=30).json()
        if j.get("status") == "Succeeded":
            result = j["result"]
            break
        if j.get("status") == "Failed":
            raise HTTPException(502, "Content Understanding: Analyse fehlgeschlagen.")
    if result is None:
        raise HTTPException(504, "Content Understanding: Zeitüberschreitung.")
    words = []
    for c in result.get("contents", []):
        for page in c.get("pages", []):
            pno = page.get("pageNumber", 1)
            for w in page.get("words", []):
                box = _parse_source(w.get("source", ""))
                if box:
                    words.append((w["content"], box, pno))
    return words


# ---------- PII-Kandidaten sammeln (ohne zu schwärzen) ----------
def collect_hits(text: str, lang: str, opts: dict):
    """-> [(start, ende, kategorie, score, standardmäßig_schwärzen)]"""
    hits = []
    for e in detect_pii(text, lang, opts["phi"]):
        hits.append((e.offset, e.offset + e.length, e.category, round(e.confidence_score, 2), should_redact(e, opts)))
    for term in opts["custom"]:
        try:
            if opts["custom_regex"]:
                for m in re.finditer(term, text, re.IGNORECASE):
                    if m.group():
                        hits.append((m.start(), m.end(), "Eigene Regel", 1.0, True))
            else:
                low, t = text.lower(), term.lower()
                i = low.find(t)
                while i != -1:
                    hits.append((i, i + len(term), "Eigene Angabe", 1.0, True))
                    i = low.find(t, i + len(t))
        except re.error:
            pass
    return hits


def words_to_candidates(words, lang: str, opts: dict):
    """Aus Wörtern + Positionen die PII-Kandidaten bauen.

    words: [(wort, [x0,y0,x1,y1], seite)] in Lesereihenfolge.
    Der Text wird pro Seite zusammengesetzt (in MAX-große Blöcke für die Language-API),
    die gefundenen PII-Bereiche werden auf die überlappenden Wort-Boxen abgebildet.
    """
    candidates: list = []
    cid = 0
    pages: dict = {}
    order: list = []
    for wtext, box, page in words:
        if page not in pages:
            pages[page] = []
            order.append(page)
        pages[page].append((wtext, box))
    for page in order:
        text, spans = "", []
        for wtext, box in pages[page]:
            if text and len(text) + len(wtext) + 1 > MAX:
                cid = _emit(text, spans, page, lang, opts, candidates, cid)
                text, spans = "", []
            start = len(text)
            text += wtext
            spans.append((start, len(text), box))
            text += " "
        cid = _emit(text, spans, page, lang, opts, candidates, cid)
    return candidates


def _emit(text, spans, page, lang, opts, candidates, cid):
    if not text.strip():
        return cid
    for a, b, cat, score, default in collect_hits(text, lang, opts):
        boxes = [box for s, en, box in spans if s < b and a < en]
        if boxes:
            candidates.append(
                {
                    "id": cid,
                    "category": cat,
                    "text": text[a:b],
                    "page": page,
                    "score": score,
                    "default": default,
                    "boxes": boxes,
                }
            )
            cid += 1
    return cid


# ---------- Analyse (Schritt 1) ----------
def analyze_pdf(data: bytes, opts: dict):
    """PDF: Text + Wort-Koordinaten via PyMuPDF, dann PII-Kandidaten bilden."""
    doc = fitz.open(stream=data, filetype="pdf")
    sample = ""
    for p in doc:
        sample += p.get_text()
        if len(sample) > 4000:
            break
    lang = detect_lang(sample)
    words = []
    for pno, page in enumerate(doc, 1):
        for w in page.get_text("words"):
            words.append((w[4], [w[0], w[1], w[2], w[3]], pno))
    doc.close()
    return lang, words_to_candidates(words, lang, opts)


def analyze_image(data: bytes, opts: dict):
    """Bild: Text + Wort-Koordinaten via Content Understanding (OCR), dann PII-Kandidaten."""
    words = cu_ocr(data)
    lang = detect_lang(" ".join(w[0] for w in words))
    return lang, words_to_candidates(words, lang, opts)


# ---------- Schwärzen anwenden (Schritt 2) ----------
def apply_pdf(data: bytes, cands: list):
    """Echte Redaction ins PDF: Text unter den Boxen wird entfernt (nicht nur überdeckt)."""
    doc = fitz.open(stream=data, filetype="pdf")
    pages = {i: p for i, p in enumerate(doc, 1)}
    for c in cands:
        page = pages.get(c["page"])
        if page:
            for box in c["boxes"]:
                page.add_redact_annot(fitz.Rect(box), fill=(0, 0, 0))
    for p in doc:
        p.apply_redactions()
    out = doc.tobytes(deflate=True, garbage=3)
    doc.close()
    return out, "application/pdf"


def apply_image(data: bytes, cands: list):
    """Schwarze Rechtecke auf das Bild zeichnen und als PNG zurückgeben."""
    img = Image.open(BytesIO(data)).convert("RGB")
    d = ImageDraw.Draw(img)
    for c in cands:
        for box in c["boxes"]:
            d.rectangle(box, fill=(0, 0, 0))
    out = BytesIO()
    img.save(out, "PNG")
    return out.getvalue(), "image/png"


def pdf_previews(data: bytes, dpi: int = 120):
    """PDF-Seiten als base64-PNG rendern (browserunabhängige Vorschau)."""
    doc = fitz.open(stream=data, filetype="pdf")
    pages = [base64.b64encode(p.get_pixmap(dpi=dpi).tobytes("png")).decode() for p in doc]
    doc.close()
    return pages


# ---------- Endpunkte ----------
@app.post("/analyze")
async def analyze_endpoint(
    file: UploadFile = File(...),
    categories: str = Form(""),
    all_others: bool = Form(False),
    min_score: float = Form(0.5),
    allowlist: str = Form(""),
    phi: bool = Form(False),
    custom: str = Form(""),
    custom_regex: bool = Form(False),
):
    """Schritt 1: Datei analysieren und PII-Kandidaten (ohne Schwärzen) zurückgeben."""
    if not (file.filename or "").lower().endswith((".pdf", *[f".{e}" for e in IMG_EXT])):
        raise HTTPException(400, "Nur PDF- oder Bilddateien (PNG, JPG …) werden unterstützt.")
    ext = (file.filename or "").lower().rsplit(".", 1)[-1]
    opts = {
        "cats": {c.strip() for c in categories.split(",") if c.strip()},
        "all_others": all_others,
        "min_score": min_score,
        "allow": [t.strip().lower() for t in allowlist.replace(",", "\n").splitlines() if t.strip()],
        "phi": phi,
        "custom": [t.strip() for t in custom.splitlines() if t.strip()],
        "custom_regex": custom_regex,
    }
    data = await file.read()
    try:
        if ext == "pdf":
            lang, cands = analyze_pdf(data, opts)
            kind = "pdf"
        else:
            lang, cands = analyze_image(data, opts)
            kind = "img"
    except HTTPException:
        raise
    except Exception as ex:
        raise HTTPException(500, f"Fehler bei der Analyse: {ex}") from ex
    aid = uuid.uuid4().hex
    ANALYSES[aid] = {"kind": kind, "data": data, "candidates": cands}
    if len(ANALYSES) > 20:
        ANALYSES.pop(next(iter(ANALYSES)))
    return {
        "analysis_id": aid,
        "filename": file.filename,
        "language": lang,
        "candidates": [{k: c[k] for k in ("id", "category", "text", "page", "score", "default")} for c in cands],
        "original_preview": pdf_previews(data) if kind == "pdf" else None,
    }


class ApplyReq(BaseModel):
    analysis_id: str
    accepted_ids: list[int]


@app.post("/apply")
async def apply_endpoint(req: ApplyReq):
    """Schritt 2: Nur die bestätigten Treffer schwärzen und die fertige Datei zurückgeben."""
    a = ANALYSES.get(req.analysis_id)
    if not a:
        raise HTTPException(404, "Analyse nicht gefunden – bitte erneut analysieren.")
    ids = set(req.accepted_ids)
    accepted = [c for c in a["candidates"] if c["id"] in ids]
    out, mime = (apply_pdf if a["kind"] == "pdf" else apply_image)(a["data"], accepted)
    return {
        "mime": mime,
        "count": len(accepted),
        "data": base64.b64encode(out).decode(),
        "previews": pdf_previews(out) if a["kind"] == "pdf" else None,
    }


app.mount("/", StaticFiles(directory="web", html=True), name="static")
