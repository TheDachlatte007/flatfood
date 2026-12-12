# Flatfood — Project Handoff & Checkpoints

- **Stand:** 2026-12-12
- **Repo:** `C:\Users\scheb\dev\flatfood` (Branch `flatfood-first-settlement`, Basis `694e809`, Remote `origin/main` auf GitHub)
- **Live-Instanz (TrueNAS):** `http://192.168.178.32:8080/` (`ghcr.io/thedachlatte007/flatfood:latest`, gebaut via `.github/workflows/docker.yml` bei Push auf `main`)

## Aktueller Auftrag & Ergebnis

Umstellung von Flatfood auf den scan-freien WG-Beleg-Workflow analog zur Google-Sheets-WG-Abrechnung (`wg-abrechnung.xlsx`, Sheet-ID `1To45rK15pO8ZkEmMMbZzBnVTMECZxWVL4bEi2tc6_I4`):

1. **Backend (`app/db.py`, `app/engine.py`, `app/services.py`, `app/main.py`):**
   - Neue Kategorie `tierisch` (`Nicht-Vegan / Tierisch`, `required_tag='tierisch'`) inkl. idempotenter SQLite-Migration `migration_tierisch_v1` (vergibt `tierisch` automatisch an bestehende Personen mit `fleisch`, `milch` oder `ei`).
   - Neues Feld `item.split_mode` (`'tmm'` = In-Town nach Anwesenheitstagen, `'equal'` = Zeitlos gleichmäßig für alle aktiven Personen unabhängig von Tagen) inkl. automatischer `ALTER TABLE item ADD COLUMN split_mode` Migration für Bestands-DBs.
   - Neuer Endpoint `POST /api/receipts/quick` für direkte Beleg-Erfassung aus `vegan_cents` + `non_vegan_cents` mit optionalem Sofort-Confirm.
   - `month_summary` liefert zusätzlich `days_in_month`, `days_na`, `in_town_haben`/`soll`, `zeitlos_haben`/`soll`/`saldo`, `vegan_haben`/`non_vegan_haben`, `vegan_cost_per_tmm`.
   - `list_receipts` liefert `vegan_cents`, `non_vegan_cents`, `zeitlos_cents` pro Beleg.
2. **Frontend (`web/index.html`, `web/js/app.js`, `web/sw.js`):**
   - Scan-/Foto-Upload aus `#view-capture` entfernt; ersetzt durch Schnellerfassung **Vegangeld (€) + Nicht-Vegangeld / Tierisch (€) → Gesamtbetrag (€)** sowie Auswahl `In-Town` vs. `Zeitlos` und optionalem Einzelposten-Editor (`📝 Einzelposten bearbeiten`).
   - Dashboard erweitert um **Abrechnungstabelle (Excel-Schema)** (`Tage NA`, `Tage da`, `Ausgelegt Vegan/Tierisch`, `Anteil In-Town`, `Zeitlos (+/-)`, `Zu Zahlen / Saldo`, Kontrollsumme).
   - Anwesenheits-Modal koppelt `Tage NA` und `Tage da` gegen die echten Tage im Monat (`days_in_month`).
   - Service Worker Cache auf `flatfood-v2` erhöht.
3. **Konfiguration (`docker-compose.yml`, `.env.example`):**
   - `PARSER=none` gesetzt.

## Ausgeführte Tests & Checks

- `.\.venv\Scripts\python.exe -m pytest -v`: **25/25 passed** (inkl. Excel-`Okt26`-Abgleich, Vegan-vs-Tierisch-Quick-Schema, Zeitlos-Split und Legacy-DB-Migration).
- `node --check web/js/app.js`: ohne Fehler.
- DOM-ID-Abgleich `web/js/app.js` ↔ `web/index.html`: `Missing: []`.

## Geänderte Dateien (uncommittet)

- `README.md`, `docker-compose.yml`, `.env.example`
- `app/db.py`, `app/engine.py`, `app/services.py`, `app/main.py`
- `web/index.html`, `web/js/app.js`, `web/sw.js`
- `tests/test_engine.py`, `tests/test_api.py`
- `docs/ai/HANDOFF.md`, untracked `Start-Flatfood.cmd`

## Nächster Schritt

- Auf Daniels Freigabe prüfen, ob die Änderungen auf `main` gepusht werden sollen (triggert GHCR-Docker-Build für TrueNAS) und anschließend auf TrueNAS Image pullen/neu starten sowie mit Excel-Zahlen abgleichen.
