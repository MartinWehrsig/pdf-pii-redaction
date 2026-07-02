# Architektur

Die App prüft und schwärzt personenbezogene Daten (PII) in **PDFs** und **Bildern** –
mit einem **Zwei-Schritt-Ablauf**, bei dem der Nutzer jeden Treffer selbst bestätigt.

## Laufzeit-Ablauf (Zwei Schritte)

```mermaid
flowchart TB
    U["🌐 Browser (web/index.html)"]

    subgraph S["🖥️ FastAPI-App (app.py)"]
      A["POST /analyze<br/>erkennt Treffer – schwärzt noch NICHT"]
      AP["POST /apply<br/>schwärzt nur bestätigte Treffer"]
      ST["🗄️ Zwischenspeicher<br/>analysis_id → Datei + Kandidaten"]
    end

    subgraph AZ["☁️ Azure AI Services (eine Ressource)"]
      LANG["Azure AI Language<br/>Sprache + PII"]
      CU["Content Understanding<br/>prebuilt-read (OCR)"]
    end

    U -->|"1 · Datei + Optionen"| A
    A -->|"Bild: OCR"| CU
    CU -->|"Wörter + Boxen"| A
    A -->|"Text"| LANG
    LANG -->|"PII-Entitäten"| A
    A --> ST
    A -->|"Trefferliste (mit Vorauswahl)"| U

    U -->|"2 · bestätigte IDs (Häkchen)"| AP
    ST --> AP
    AP -->|"geschwärzte Datei + Vorschau (PNG)"| U

    Cred["🔐 Entra ID (az login / Managed Identity)"] -.-> LANG
    Cred -.-> CU
```

**Kurz:**
1. **Analysieren:** Datei hoch → Text gewinnen (PDF: PyMuPDF direkt, Bild: Content-Understanding-OCR) → PII via Azure AI Language → Trefferliste zurück (nichts wird geschwärzt). Datei + Boxen liegen serverseitig unter einer `analysis_id`.
2. **Anwenden:** Der Nutzer hakt Treffer ab → nur diese werden geschwärzt (PDF: echte Redaction, Bild: schwarze Rechtecke) → Ergebnis + Vorschau zurück.

Die Boxen liegen **serverseitig** – der Browser schickt nur die bestätigten IDs zurück.

## Bereitstellung auf Azure (azd)

```mermaid
flowchart LR
    Dev["👩‍💻 azd up"] --> RG

    subgraph RG["Resource Group"]
      APP["App Service (Linux, Python)<br/>FastAPI/uvicorn · System-Managed-Identity"]
      AI["Azure AI Services (AIServices)<br/>Language + Content Understanding"]
    end

    APP -->|"Entra-ID-Token<br/>(Rolle: Cognitive Services User)"| AI
```

- **Eine** „Azure AI Services"-Ressource deckt Language (PII) **und** Content Understanding (OCR) ab.
- Die Web-App authentifiziert sich per **Managed Identity** (keine Schlüssel).
- Infrastruktur als Code: [infra/main.bicep](infra/main.bicep) + [infra/resources.bicep](infra/resources.bicep).

## Module

| Datei | Zweck |
| --- | --- |
| `app.py` | FastAPI-App: Endpunkte `/analyze` und `/apply`, PDF-/Bild-Verarbeitung |
| `pii.py` | Gemeinsame PII-Logik (Azure AI Language): `detect_lang`, `detect_pii`, `should_redact` |
| `web/index.html` | Benutzeroberfläche (Prüfen & Abhaken) |
