# PDF & Bilder – Persönliche Daten prüfen & schwärzen

Eine kleine Web-App, die **personenbezogene Daten (PII)** in **PDFs** und **Bildern**
automatisch erkennt und schwärzt. Der Nutzer prüft jeden Treffer und entscheidet
per Häkchen selbst, was tatsächlich geschwärzt wird – die Kontrolle bleibt beim Menschen.

- **PII-Erkennung:** Azure AI Language (PII-Entitäten + eigene Regeln)
- **OCR für Bilder:** Azure AI Content Understanding (`prebuilt-read`)
- **PDF-Verarbeitung:** PyMuPDF (echte Redaction – Text wird entfernt, nicht nur überdeckt)
- **Auth:** Microsoft Entra ID (lokal `az login`, in Azure Managed Identity) – **keine Schlüssel**

> Details zur Architektur: siehe [architektur.md](architektur.md).

## Funktionen

- PDF **und** Bilder (PNG, JPG, BMP, TIFF, WEBP)
- Zwei-Schritt-Ablauf: **Analysieren** → Treffer prüfen/abhaken → **Schwärzen anwenden**
- Kategorien wählbar (Namen, Adressen, IBAN, E-Mail, Telefon, Datum, …), PHI-Modus für Gesundheitsdaten
- Mindest-Sicherheit (Confidence-Schwelle), Allowlist (nie schwärzen) und eigene Begriffe/Regex (immer)
- Vergleichsansicht Original ↔ geschwärzt, browserunabhängige Vorschau (PDF wird als Bild gerendert)

## Voraussetzungen

- Python 3.12+
- Eine **„Azure AI Services"**-Ressource (`kind=AIServices`) mit Custom-Subdomain in einer
  [Content-Understanding-Region](https://learn.microsoft.com/azure/ai-services/content-understanding/language-region-support)
  (z. B. `swedencentral`, `westeurope`, `eastus`).
- Deiner Anmeldung/Identität muss die Rolle **Cognitive Services User** auf der Ressource zugewiesen sein.
- [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) (`az login`)
- Zum Deployen: [Azure Developer CLI (azd)](https://learn.microsoft.com/azure/developer/azure-developer-cli/install-azd)

## Lokal starten

```powershell
# 1) Virtuelle Umgebung + Abhängigkeiten
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2) Konfiguration: .env aus Vorlage erstellen und Endpoint(s) eintragen
Copy-Item .env.example .env
#   -> LANGUAGE_ENDPOINT und CONTENT_UNDERSTANDING_ENDPOINT setzen
#      (bei einer AIServices-Ressource für beide derselbe Endpoint)

# 3) Anmelden (für Entra-ID-Auth)
az login

# 4) Starten
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Dann [http://127.0.0.1:8000](http://127.0.0.1:8000) öffnen.

> Tipp: Öffne die App in einem echten Browser (Edge/Chrome). Die Vorschau funktioniert
> aber auch anderswo, da PDFs serverseitig als Bild gerendert werden.

## Auf Azure bereitstellen (azd)

Ein Befehl provisioniert die Ressourcen (App Service + Azure AI Services inkl. RBAC) und
deployt die App:

```powershell
azd up
```

- Beim ersten Lauf fragt azd nach **Umgebungsname**, **Subscription** und **Region**
  (nur Content-Understanding-Regionen sind zugelassen).
- Danach genügt `azd deploy` für Code-Updates bzw. `azd down` zum Abbauen.

Die Infrastruktur (Bicep) liegt in [infra/](infra/); die azd-Konfiguration in [azure.yaml](azure.yaml).
Die App authentifiziert sich in Azure per **System-Managed-Identity** – es werden keine
Schlüssel gespeichert.

## Konfiguration (.env)

| Variable | Zweck |
| --- | --- |
| `LANGUAGE_ENDPOINT` | Endpoint für die PII-Erkennung (Azure AI Language). Pflicht. |
| `CONTENT_UNDERSTANDING_ENDPOINT` | Endpoint für OCR (Content Understanding). Pflicht. |

Eine einzige AIServices-Ressource bedient Language **und** Content Understanding – dann
trägst du für beide Endpoint-Variablen denselben Wert ein. Siehe [.env.example](.env.example).

## Projektstruktur

```
app.py            # FastAPI-App: Zwei-Schritt-Ablauf (analyze/apply)
pii.py            # Gemeinsame PII-Logik (Azure AI Language)
web/index.html    # Benutzeroberfläche (Prüfen & Abhaken)
infra/            # Bicep-Infrastruktur (App Service + Azure AI Services + RBAC)
azure.yaml        # Azure Developer CLI (azd) Konfiguration
pyproject.toml    # Projekt-Metadaten
requirements.txt  # Python-Abhängigkeiten
.env.example      # Vorlage für die lokale Konfiguration
architektur.md    # Architektur-Diagramme
```

## Sicherheit

- Authentifizierung ausschließlich über **Microsoft Entra ID** (keine API-Schlüssel im Code).
- In Azure ist die Schlüssel-Authentifizierung auf der AI-Ressource deaktiviert (`disableLocalAuth`).
- Beim Schwärzen von PDFs wird der Text **entfernt** (Redaction), nicht nur überdeckt.
- Hochgeladene Dateien werden nur im Arbeitsspeicher verarbeitet (kein persistentes Speichern).
