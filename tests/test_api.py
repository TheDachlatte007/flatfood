import io
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app, get_db
import app.main as main_mod
from app.db import connect, init_db


@pytest.fixture
def client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    receipts_dir = data_dir / "receipts"
    receipts_dir.mkdir()
    db_path = data_dir / "test.db"

    test_settings = Settings(
        data_dir=data_dir,
        gemini_api_key=None,
        gemini_model="gemini-3.8-flash",
        parser="mock",
        ollama_url="http://localhost:11434",
        ollama_model="qwen2.5vl:7b",
        app_pin=None,
        max_upload_mb=15,
    )
    monkeypatch.setattr(main_mod, "settings", test_settings)

    # Initialize db with seed categories
    init_db(db_path, None)

    def override_get_db():
        conn = connect(db_path)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_meta_and_health(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    r = client.get("/api/meta")
    assert r.status_code == 200
    assert r.json()["has_persons"] is False


def test_person_crud(client):
    # Create person
    r = client.post("/api/persons", json={"name": "Daniel", "color": "#10b981", "tags": ["vegan"]})
    assert r.status_code == 200
    p1 = r.json()
    assert p1["name"] == "Daniel"
    assert p1["tags"] == ["vegan"]

    # Create second person
    r = client.post("/api/persons", json={"name": "Mitbewohner", "color": "#3b82f6", "tags": ["fleisch", "milch", "alkohol"]})
    assert r.status_code == 200
    p2 = r.json()

    # List
    r = client.get("/api/persons")
    assert len(r.json()) == 2

    # Update
    r = client.patch(f"/api/persons/{p1['id']}", json={"tags": ["vegan", "bio-kulanz"]})
    assert r.status_code == 200
    assert "bio-kulanz" in r.json()["tags"]


def test_receipt_mock_upload_and_confirm(client):
    # 1. Create 2 persons
    p1 = client.post("/api/persons", json={"name": "Daniel", "tags": []}).json()
    p2 = client.post("/api/persons", json={"name": "Mitbewohner", "tags": ["fleisch", "alkohol", "milch"]}).json()

    # 2. Upload dummy image with parser=mock
    fake_img = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"fakeimagecontent" * 10
    files = {"image": ("bon.jpg", fake_img, "image/jpeg")}
    data = {"buyer_id": p1["id"], "month_id": "2026-11"}
    r = client.post("/api/receipts/upload", files=files, data=data)
    assert r.status_code == 200
    rec = r.json()
    assert rec["status"] == "draft"
    assert rec["store"] == "Edeka"
    assert len(rec["items"]) > 0

    # 3. Check items classified
    item_names = [i["name"] for i in rec["items"]]
    assert "Bio Hafermilch 1L" in item_names

    # 4. Confirm receipt -> auto learns rules
    r = client.post(f"/api/receipts/{rec['id']}/confirm")
    assert r.status_code == 200
    confirmed = r.json()
    assert confirmed["status"] == "confirmed"
    assert "learn_result" in confirmed

    # 5. Set presence
    r = client.post("/api/months/2026-11/presence", json={"days": {p1["id"]: 25, p2["id"]: 25}})
    assert r.status_code == 200
    month = r.json()
    assert month["total_cents"] > 0
    assert len(month["transfers"]) >= 0


def test_product_rules_crud(client):
    cats = client.get("/api/categories").json()
    basis_cat = next(c["id"] for c in cats if c["key"] == "basis")

    # Create product rule
    r = client.post("/api/products", json={"pattern": "Haferdrink Vanille", "category_id": basis_cat})
    assert r.status_code == 200
    prod = r.json()
    assert prod["norm_pattern"] == "haferdrink vanille"

    # Search
    r = client.get("/api/products?q=vanille")
    assert r.status_code == 200
    assert r.json()["total"] == 1

    # Bulk update
    r = client.post("/api/products/bulk", json={"ids": [prod["id"]], "flag": "review"})
    assert r.status_code == 200

    # Export CSV
    r = client.get("/api/products/export-csv")
    assert r.status_code == 200
    assert "haferdrink vanille" in r.text.lower()


def test_backup_sqlite_download_and_restore(client):
    # 1. Download active SQLite backup
    r = client.get("/api/backup/sqlite")
    assert r.status_code == 200
    db_bytes = r.content
    assert db_bytes.startswith(b"SQLite format 3\000")

    # 2. Try restore with invalid file (should fail)
    files = {"file": ("corrupt.db", b"not-a-sqlite-file", "application/x-sqlite3")}
    r_bad = client.post("/api/backup/restore", files=files)
    assert r_bad.status_code == 400

    # 3. Restore valid backup
    files_good = {"file": ("backup.db", db_bytes, "application/x-sqlite3")}
    r_good = client.post("/api/backup/restore", files=files_good)
    assert r_good.status_code == 200
    assert r_good.json()["status"] == "ok"


def test_quick_receipt_vegan_and_non_vegan(client):
    p_daniel = client.post("/api/persons", json={"name": "Daniel", "tags": []}).json()
    p_max = client.post("/api/persons", json={"name": "Max", "tags": ["tierisch"]}).json()
    p_tim = client.post("/api/persons", json={"name": "Tim", "tags": ["tierisch"]}).json()

    r = client.post("/api/receipts/quick", json={
        "buyer_id": p_max["id"],
        "month_id": "2026-12",
        "store": "Edeka",
        "split_mode": "tmm",
        "vegan_cents": 7000,
        "non_vegan_cents": 4500,
        "confirm": True,
    })
    assert r.status_code == 200
    rec = r.json()
    assert rec["status"] == "confirmed"
    assert rec["total_cents"] == 11500
    assert len(rec["items"]) == 2

    recs = client.get("/api/receipts?month=2026-12").json()
    assert len(recs) == 1
    assert recs[0]["vegan_cents"] == 7000
    assert recs[0]["non_vegan_cents"] == 4500

    m = client.post("/api/months/2026-12/presence", json={
        "days": {p_daniel["id"]: 25, p_max["id"]: 25, p_tim["id"]: 20}
    }).json()
    assert m["days_in_month"] == 31
    assert m["in_town_total_cents"] == 11500
    by_id = {p["id"]: p for p in m["persons"]}
    assert by_id[p_daniel["id"]]["days_na"] == 6
    assert by_id[p_daniel["id"]]["soll"] == 2500
    assert by_id[p_daniel["id"]]["non_vegan_soll"] == 0
    assert by_id[p_max["id"]]["soll"] == 5000
    assert by_id[p_tim["id"]]["soll"] == 4000
    transfers = {(t["from_id"], t["to_id"]): t["cents"] for t in m["transfers"]}
    assert transfers[(p_daniel["id"], p_max["id"])] == 2500
    assert transfers[(p_tim["id"], p_max["id"])] == 4000


def test_quick_receipt_zeitlos(client):
    p1 = client.post("/api/persons", json={"name": "Daniel", "tags": []}).json()
    p2 = client.post("/api/persons", json={"name": "Max", "tags": ["tierisch"]}).json()
    p3 = client.post("/api/persons", json={"name": "Tim", "tags": ["tierisch"]}).json()

    r = client.post("/api/receipts/quick", json={
        "buyer_id": p2["id"],
        "month_id": "2026-11",
        "store": "Küche",
        "split_mode": "equal",
        "vegan_cents": 3000,
        "non_vegan_cents": 0,
        "confirm": True,
    })
    assert r.status_code == 200

    # Even with Tim having 0 days, zeitlos splits equally across all 3 active persons (10.00 € each)
    m = client.post("/api/months/2026-11/presence", json={
        "days": {p1["id"]: 20, p2["id"]: 20, p3["id"]: 0}
    }).json()
    assert m["zeitlos_total_cents"] == 3000
    assert m["in_town_total_cents"] == 0
    by_id = {p["id"]: p for p in m["persons"]}
    assert by_id[p1["id"]]["zeitlos_soll"] == 1000
    assert by_id[p3["id"]]["zeitlos_soll"] == 1000
    assert by_id[p2["id"]]["zeitlos_saldo"] == 2000


def test_migration_tierisch_from_legacy_db(tmp_path):
    legacy_db = tmp_path / "legacy.db"
    conn = connect(legacy_db)
    # Minimal legacy schema without item.split_mode and without 'tierisch' category
    conn.executescript("""
        CREATE TABLE setting (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE person (id INTEGER PRIMARY KEY, name TEXT NOT NULL, color TEXT NOT NULL DEFAULT '#3b82f6', active INTEGER NOT NULL DEFAULT 1, tags TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE category (id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', required_tag TEXT, mode TEXT NOT NULL DEFAULT 'shared', color TEXT NOT NULL DEFAULT '#64748b', sort INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE month (id TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'open', closed_at TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE presence (month_id TEXT NOT NULL, person_id INTEGER NOT NULL, days INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (month_id, person_id));
        CREATE TABLE receipt (id INTEGER PRIMARY KEY, month_id TEXT NOT NULL, store TEXT, date TEXT, total_cents INTEGER, buyer_id INTEGER, image_path TEXT, image_sha256 TEXT, parser TEXT, parse_error TEXT, raw_json TEXT, note TEXT, status TEXT NOT NULL DEFAULT 'draft', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, confirmed_at TEXT);
        CREATE TABLE product (id INTEGER PRIMARY KEY, pattern TEXT NOT NULL, norm_pattern TEXT NOT NULL, store TEXT, category_id INTEGER NOT NULL, source TEXT NOT NULL DEFAULT 'manual', status TEXT NOT NULL DEFAULT 'confirmed', flag TEXT NOT NULL DEFAULT 'sure', conflict INTEGER NOT NULL DEFAULT 0, hits INTEGER NOT NULL DEFAULT 0, last_seen TEXT, note TEXT, seed_category_key TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE item (id INTEGER PRIMARY KEY, receipt_id INTEGER NOT NULL, pos INTEGER NOT NULL DEFAULT 0, name TEXT NOT NULL, norm_name TEXT NOT NULL DEFAULT '', qty REAL NOT NULL DEFAULT 1, price_cents INTEGER NOT NULL, category_id INTEGER NOT NULL, suggested_category_id INTEGER, override_persons TEXT, source TEXT NOT NULL DEFAULT 'none', match_kind TEXT, review INTEGER NOT NULL DEFAULT 0, product_id INTEGER);
        CREATE TABLE payment (id INTEGER PRIMARY KEY, month_id TEXT NOT NULL, from_id INTEGER NOT NULL, to_id INTEGER NOT NULL, cents INTEGER NOT NULL, date TEXT, note TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO category(key, name, required_tag, mode) VALUES ('basis', 'Basis / Vegan', NULL, 'shared');
        INSERT INTO category(key, name, required_tag, mode) VALUES ('fleisch', 'Fleisch', 'fleisch', 'shared');
        INSERT INTO person(id, name, tags) VALUES (1, 'Daniel', '[]');
        INSERT INTO person(id, name, tags) VALUES (2, 'Tim', '["fleisch","alkohol","milch","ei"]');
    """)
    conn.commit()
    conn.close()

    init_db(legacy_db, None)

    conn2 = connect(legacy_db)
    cols = {r[1] for r in conn2.execute("PRAGMA table_info(item)").fetchall()}
    assert "split_mode" in cols
    assert conn2.execute("SELECT 1 FROM category WHERE key='tierisch'").fetchone() is not None
    tags_daniel = conn2.execute("SELECT tags FROM person WHERE id=1").fetchone()[0]
    tags_tim = conn2.execute("SELECT tags FROM person WHERE id=2").fetchone()[0]
    conn2.close()
    assert "tierisch" not in tags_daniel
    assert "tierisch" in tags_tim


def test_full_month_settlement_lifecycle(client):
    p_d = client.post("/api/persons", json={"name": "Daniel", "tags": []}).json()
    p_m = client.post("/api/persons", json={"name": "Max", "tags": ["tierisch"]}).json()
    p_t = client.post("/api/persons", json={"name": "Tim", "tags": ["tierisch"]}).json()

    # Add two receipts (In-Town + Zeitlos)
    r1 = client.post("/api/receipts/quick", json={
        "buyer_id": p_m["id"], "month_id": "2026-12", "store": "Edeka",
        "split_mode": "tmm", "vegan_cents": 6000, "non_vegan_cents": 4000, "confirm": True
    })
    assert r1.status_code == 200
    r2 = client.post("/api/receipts/quick", json={
        "buyer_id": p_d["id"], "month_id": "2026-12", "store": "Küche",
        "split_mode": "equal", "vegan_cents": 3000, "non_vegan_cents": 0, "confirm": True
    })
    assert r2.status_code == 200

    # Set presence (20 / 20 / 20 -> equal TmM)
    m1 = client.post("/api/months/2026-12/presence", json={
        "days": {p_d["id"]: 20, p_m["id"]: 20, p_t["id"]: 20}
    }).json()
    assert len(m1["transfers"]) > 0

    # Record all suggested payments
    for tr in m1["transfers"]:
        rp = client.post("/api/payments", json={
            "month_id": "2026-12", "from_id": tr["from_id"], "to_id": tr["to_id"], "cents": tr["cents"]
        })
        assert rp.status_code == 200

    m2 = client.get("/api/months/2026-12").json()
    assert m2["transfers"] == []
    assert all(p["saldo"] == 0 for p in m2["persons"])

    # Close month -> blocks further edits
    rc = client.post("/api/months/2026-12/close")
    assert rc.status_code == 200
    assert rc.json()["status"] == "closed"

    r_blocked = client.post("/api/receipts/quick", json={
        "buyer_id": p_d["id"], "month_id": "2026-12", "vegan_cents": 500, "non_vegan_cents": 0
    })
    assert r_blocked.status_code == 409

    # Reopen month -> delete one payment works again
    ro = client.post("/api/months/2026-12/reopen")
    assert ro.status_code == 200
    assert ro.json()["status"] == "open"
    pay_id = m2["payments"][0]["id"]
    rd = client.delete(f"/api/payments/{pay_id}")
    assert rd.status_code == 200


def test_backup_excel_aggregated_workbook(client):
    from openpyxl import load_workbook

    p_d = client.post("/api/persons", json={"name": "Daniel", "tags": []}).json()
    p_m = client.post("/api/persons", json={"name": "Max", "tags": ["tierisch"]}).json()
    p_t = client.post("/api/persons", json={"name": "Tim", "tags": ["tierisch"]}).json()

    # November 2026: In-Town (vegan + tierisch) + Zeitlos + presence + payment
    assert client.post("/api/receipts/quick", json={
        "buyer_id": p_m["id"], "month_id": "2026-11", "store": "Edeka",
        "split_mode": "tmm", "vegan_cents": 6000, "non_vegan_cents": 4000, "confirm": True
    }).status_code == 200
    assert client.post("/api/receipts/quick", json={
        "buyer_id": p_d["id"], "month_id": "2026-11", "store": "Drogerie",
        "split_mode": "equal", "vegan_cents": 3000, "non_vegan_cents": 0, "confirm": True
    }).status_code == 200
    assert client.post("/api/months/2026-11/presence", json={
        "days": {p_d["id"]: 20, p_m["id"]: 25, p_t["id"]: 15}
    }).status_code == 200
    assert client.post("/api/payments", json={
        "month_id": "2026-11", "from_id": p_t["id"], "to_id": p_m["id"], "cents": 1500, "note": "PayPal"
    }).status_code == 200

    # December 2026: one In-Town receipt
    assert client.post("/api/receipts/quick", json={
        "buyer_id": p_d["id"], "month_id": "2026-12", "store": "Rewe",
        "split_mode": "tmm", "vegan_cents": 2500, "non_vegan_cents": 0, "confirm": True
    }).status_code == 200

    resp = client.get("/api/backup/excel")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert ".xlsx" in resp.headers.get("content-disposition", "")

    wb = load_workbook(io.BytesIO(resp.content), data_only=False)
    assert wb.sheetnames == ["Übersicht", "Dez26", "Nov26"]

    # Check Übersicht references & English formulas
    ov = wb["Übersicht"]
    assert ov["A5"].value == "2026-12"
    assert ov["B5"].value == "Dez26"
    assert ov["A6"].value == "2026-11"
    assert ov["B6"].value == "Nov26"
    assert ov["F6"].value == "='Nov26'!E9"
    assert ov["A7"].value == "GESAMT"
    assert ov["J7"].value == "=SUM(J5:J6)"

    # Check Nov26 formulas and seeded rows
    nov = wb["Nov26"]
    assert nov["B3"].value == 30
    assert nov["D6"].value == "=MAX(0,$B$3-C6)"
    assert isinstance(nov["E6"].value, str) and nov["E6"].value.startswith("=SUMIFS(")
    assert nov["O9"].value == "=SUM(O6:O8)"

    # Collect all formulas across workbook to ensure valid English OOXML (no localized SUMME)
    all_values = [
        cell.value
        for sheet in wb.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if isinstance(cell.value, str)
    ]
    formulas = [v for v in all_values if v.startswith("=")]
    assert len(formulas) > 20
    assert all("SUMME" not in f for f in formulas)
    assert any("Edeka" == v for v in all_values)
    assert any("Drogerie" == v for v in all_values)
    assert any("PayPal" == v for v in all_values)
