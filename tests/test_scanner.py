# Uygulama içi tarama testlerinde gerçek ağa çıkılmaz.
import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
import platform
from threading import Event
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from backend.db.database import ROOT, closing_connection, initialize, now
from backend.security import token_hash
from backend.services import scanner, scan_targets
from collector.portatlas_collector import build_snapshot, create_snmp_engine, OIDS
from scripts import lab_ie3300
from tests.test_core import app, login, client  # noqa: F401
from tests.test_discovery import walks, snapshot, post_run

URL = "/api/discovery/targets"
SW = URL + "/5"
CONFIG = {"host": "192.0.2.1", "snmp_user": "test-ro", "auth_key": "fakeAuth9", "priv_key": "fakePriv9",
          "port_mode": "if_name", "uplink_ports": [1], "ignore_if_prefixes": ["Ap"]}


# Başarılı kayıt sonucu bekler.
def save(client, url=SW, **changes):
    result = client.put(url, json=CONFIG | changes)
    assert result.status_code == 200, result.text
    return result.json()


# Sahte switch, şifre çözümünü ve collector ayarlarını da denetler.
async def fake_walk(switch, auth_key, priv_key):
    assert auth_key == CONFIG["auth_key"] and priv_key == CONFIG["priv_key"]
    assert switch["port_mode"] == "if_name" and switch["ignore_if_prefixes"] == ["Ap"]
    return walks()


# Türkçe bilgisayar adında gerçek pysnmp motorunu ağ isteği göndermeden başlatır.
def test_unicode_computer_name(monkeypatch):
    from pysnmp.hlapi.v3arch import asyncio as hl
    monkeypatch.setattr(platform, "node", lambda: "Ağ-İstasyonu")
    original = platform.node
    engine = create_snmp_engine(hl)
    try:
        assert platform.node is original
        assert bytes(engine.snmpEngineID)[5:].startswith("Ağ-İstasyonu".encode())
    finally:
        engine.close_dispatcher()


# Yerel motor hatası ağ hatası olarak sunulmamalı, bilgisayar adı da eski haline dönmelidir.
def test_local_engine_failure(client, monkeypatch):
    from pysnmp.hlapi.v3arch import asyncio as hl
    save(client)
    monkeypatch.setattr(platform, "node", lambda: "Ağ-İstasyonu")
    original = platform.node

    # MIB yükleme hatasını hassas metinle birlikte taklit eder.
    def broken_engine():
        raise ValueError(CONFIG["auth_key"])

    monkeypatch.setattr(hl, "SnmpEngine", broken_engine)
    result = client.post(SW + "/scan")
    assert result.json()["code"] == "snmp_engine_error"
    assert CONFIG["auth_key"] not in result.text
    assert platform.node is original


# Eksik anahtar, sınır dışı değerler, bilinmeyen portlar, yanlış cihaz ve eski sürüm reddedilir.
def test_target_validation_and_version(app, client):
    for fields in [{"auth_key": "short"}, {"enabled": True, "priv_key": ""}, {"interval_minutes": 0},
                   {"interval_minutes": 1441}, {"port_map": {"110": 25}}, {"uplink_ports": [25]},
                   {"port_map": {"x": 2}}, {"host": "192.0.2.1/24"}, {"priv_protocol": "DES"}, {"snmp_port": 65536}]:
        response = client.put(SW, json=CONFIG | fields)
        assert response.status_code == 422 and "short" not in response.text
    assert client.put(URL + "/1", json=CONFIG).status_code == 422
    with closing_connection(app.state.db_path) as db:
        db.execute("UPDATE devices SET active=0 WHERE id=6")
    assert client.put(URL + "/6", json=CONFIG).status_code == 422
    first = save(client, auth_key="", priv_key="")
    assert not first["auth_key_set"] and not first["enabled"]
    assert client.put(SW, json=CONFIG).status_code == 409
    assert save(client, version=1, enabled=True)["version"] == 2
    assert client.put(SW, json=CONFIG | {"version": 1}).status_code == 409
    assert client.put(SW, json=CONFIG | {"version": 2, "uplink_ports": [29]}).status_code == 422


# Anahtarların düz ve şifreli değerleri API ile denetim kaydının dışında kalır.
def test_secrets_and_blank_update(app, client, monkeypatch):
    first = save(client)
    second = save(client, version=first["version"], auth_key="", priv_key="", enabled=True)
    assert second["auth_key_set"] and second["priv_key_set"]
    with closing_connection(app.state.db_path) as db:
        row = db.execute("SELECT * FROM scan_targets").fetchone()
        history = str([tuple(r) for r in db.execute("SELECT * FROM audit_events")])
        output = str(first) + str(second) + client.get(URL).text + history
        for field in ["auth_key", "priv_key"]:
            encrypted = row[field + "_enc"]
            assert CONFIG[field] not in encrypted and CONFIG[field] not in output and encrypted not in output
            assert Fernet(os.environ["PORTATLAS_SECRET_KEY"]).decrypt(encrypted).decode() == CONFIG[field]
    monkeypatch.setenv("PORTATLAS_SECRET_KEY", Fernet.generate_key().decode())
    assert client.post(SW + "/scan").json()["code"] == "key_error"


# Ortam değişkeni yokken dosya bir kez oluşturulur, yeniden kullanılır.
def test_key_file_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("PORTATLAS_SECRET_KEY")
    monkeypatch.setattr(scan_targets, "KEY_FILE", tmp_path / "data/secret.key")
    encrypted = scan_targets.cipher().encrypt(b"temporary")
    assert scan_targets.cipher().decrypt(encrypted) == b"temporary"


# Rol doğrulaması ve CSRF kontrolü hedef işlemlerinin tamamında çalışır.
def test_permissions(app, client):
    save(client)
    with TestClient(app) as tech:
        login(tech, "teknisyen")
        assert tech.get(URL).json()[0]["auth_key_set"]
        assert tech.put(SW, json=CONFIG).status_code == 403
        assert tech.delete(SW).status_code == 403
        assert tech.post(SW + "/scan").status_code == 403
    del client.headers["X-CSRF-Token"]
    assert client.post(SW + "/scan").status_code == 403


# Başarılı tarama öneri üretir, tek dahili kimlik kullanır, silinen hedefin gözlemleri kalır.
def test_scan_and_internal_token(app, client, monkeypatch):
    monkeypatch.setattr(scanner, "walk_switch", fake_walk)
    target = save(client)
    before = client.get("/api/connections").json()
    result = client.post(SW + "/scan").json()
    assert result["opened"] == 2
    assert client.post(SW + "/scan").json()["updated"] == 2
    assert client.get("/api/connections").json() == before
    after = client.get(URL).json()[0]
    assert after["last_attempt_at"] and after["last_success_at"] and after["last_status"] == "ok"
    assert client.get("/api/discovery/overview").json()["tokens"] == []
    with closing_connection(app.state.db_path) as db:
        assert db.execute("SELECT scan_target_id FROM discovery_runs WHERE id=?", (result["run_id"],)).fetchone()[0] == target["id"]
        tokens = db.execute("SELECT id FROM collector_tokens WHERE kind='internal'").fetchall()
        assert len(tokens) == 1
        db.execute("UPDATE collector_tokens SET token_hash=? WHERE kind='internal'", (token_hash("internal-test"),))
        assert post_run(client, "internal-test", snapshot()).status_code == 401
        assert client.post(f"/api/discovery/tokens/{tokens[0][0]}/revoke").status_code == 404
        assert client.delete(SW).status_code == 200
        assert db.execute("SELECT COUNT(*) FROM discovery_runs WHERE scan_target_id IS NULL").fetchone()[0] == 2
        history = client.get("/api/discovery/runs").json()
        assert history["total"] == 2 and history["runs"][0]["source"] == "snmp"
        assert len(client.get(f"/api/discovery/runs/{result['run_id']}").json()["ports"]) == 4
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


# İstisna metinleri anahtar içerse bile kayda geçmez, boş çalışma son başarıyı değiştirmez.
def test_failed_scan_and_empty_snapshot(app, client, monkeypatch):
    save(client, auth_key="", priv_key="")
    assert client.post(SW + "/scan").json()["code"] == "missing_keys"
    save(client, version=1)
    monkeypatch.setattr(scanner, "walk_switch", fake_walk)
    assert client.post(SW + "/scan").status_code == 200
    last = client.get(URL).json()[0]

    # Hata metninin yanlışlıkla anahtar içermesini taklit eder.
    async def failure(switch, auth_key, priv_key):
        raise OSError(auth_key + priv_key)

    # Erişilebilir fakat veri sunmayan switch'i taklit eder.
    async def empty(*args, **kwargs):
        return {}

    for fake in (failure, empty):
        monkeypatch.setattr(scanner, "walk_switch", fake)
        result = client.post(SW + "/scan")
        assert result.status_code == 502
        target = client.get(URL).json()[0]
        assert target["last_error"] and target["last_status"] == "error"
        assert target["last_success_at"] == last["last_success_at"] and target["last_run_id"] == last["last_run_id"]
        with closing_connection(app.state.db_path) as db:
            assert db.execute("SELECT COUNT(*) FROM discovery_runs").fetchone()[0] == 1
            assert CONFIG["auth_key"] not in str(target) + result.text + str([tuple(r) for r in db.execute("SELECT * FROM audit_events")])


# Okuma sırasında yazma kilidi tutulmaz, aynı hedef ikinci kez çalıştırılamaz.
def test_concurrent_scans(app, client, monkeypatch):
    started, finish = Event(), Event()
    target = save(client)

    # İlk okumayı ikinci istek bitene kadar bekletir.
    async def delayed(*args, **kwargs):
        started.set()
        assert finish.wait(8)
        return walks()

    monkeypatch.setattr(scanner, "walk_switch", delayed)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(scanner.scan_target, app.state.db_path, target["id"])
        try:
            assert started.wait(3)
            assert client.get(URL).json()[0]["last_status"] == "running"
            assert client.post(SW + "/scan").status_code == 409
            assert client.delete(SW).status_code == 409
            assert client.put(SW, json=CONFIG | {"version": 1}).status_code == 409
        finally:
            finish.set()
        assert future.result()["run_id"]


# Yalnızca etkin, bekleme süresi dolmuş ve boşta olan hedefler seçilir.
def test_due_targets_and_recovery(app, client, monkeypatch):
    path = app.state.db_path
    target = save(client, enabled=True)
    save(client, URL + "/6", enabled=False)
    assert scanner.due_targets(path) == [target["id"]]
    with closing_connection(path) as db:
        db.execute("UPDATE scan_targets SET last_attempt_at=?", (now(),))
        assert not scanner.due_targets(path)
        db.execute("UPDATE scan_targets SET last_attempt_at='2000-01-01T00:00:00+00:00',last_status='running' WHERE enabled=1")
        assert not scanner.due_targets(path)
        assert client.post(SW + "/scan").status_code == 409
        scanner.recover_running(path)
        assert db.execute("SELECT last_status FROM scan_targets WHERE enabled=1").fetchone()[0] == "error"
        assert scanner.due_targets(path) == [target["id"]]
        monkeypatch.setattr(scanner, "walk_switch", fake_walk)
        asyncio.run(scanner.run_scan(path, target["id"], scheduled=True))
        assert asyncio.run(scanner.run_scan(path, target["id"], scheduled=True)) is None
        assert not scanner.due_targets(path)


# Uygulama kapanışı bekleyen ağ okumasını iptal eder ve hedefi çalışıyor durumunda bırakmaz.
def test_scheduler_lifespan(app, monkeypatch):
    started = Event()

    # Sunucu kapanana kadar ağ yanıtını bekler.
    async def waiting(*args, **kwargs):
        started.set()
        await asyncio.Event().wait()

    with TestClient(app) as c:
        login(c)
        save(c, enabled=True)
    monkeypatch.setattr(scanner, "walk_switch", waiting)
    monkeypatch.setenv("PORTATLAS_SCHEDULER", "true")
    with TestClient(app):
        assert started.wait(4)
    with closing_connection(app.state.db_path) as db:
        assert db.execute("SELECT last_status FROM scan_targets").fetchone()[0] == "error"


# Dahili Ap1/1 adı Te1/1 ile aynı port numarasına dönüşmemelidir.
def test_ignore_internal_port():
    tables = walks()
    tables["if_name"].extend([(OIDS["if_name"] + ".105", "Ap1/1")])
    tables["base_port_if_index"].append((OIDS["base_port_if_index"] + ".5", 105))
    result = build_snapshot({"asset_code": "IE", "port_mode": "if_name", "ignore_if_prefixes": ["Ap"]}, tables)
    assert [p["number"] for p in result["ports"]] == [1, 2, 3, 4]


# 004 şemasından yükseltme mevcut token ve çalışmaların kimliğini korur.
def test_upgrade_from_004(tmp_path):
    path = tmp_path / "old.db"
    with closing_connection(path) as db:
        db.execute("CREATE TABLE schema_migrations(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
        for file in sorted((ROOT / "backend/db/migrations").glob("00[1-4]*.sql")):
            db.executescript(file.read_text(encoding="utf-8"))
            db.execute("INSERT INTO schema_migrations VALUES (?,?)", (file.name, now()))
        db.execute("INSERT INTO users(username,name,password_hash,role,created_at) VALUES ('it','IT','x','manager',?)", (now(),))
        db.execute("INSERT INTO locations(code,name,kind) VALUES ('L','Lab','facility')")
        db.execute("INSERT INTO devices(asset_code,name,device_type,location_id,created_at,updated_at) VALUES ('SW','A','switch',1,?,?)", (now(), now()))
        db.execute("INSERT INTO collector_tokens(name,token_hash,created_by,created_at) VALUES ('A','hash',1,?)", (now(),))
        db.execute("INSERT INTO discovery_runs(token_id,switch_id,source,collected_at,received_at) VALUES (1,1,'file',?,?)", (now(), now()))
    initialize(path)
    with closing_connection(path) as db:
        assert tuple(db.execute("SELECT token_id,scan_target_id FROM discovery_runs").fetchone()) == (1, None)
        assert tuple(db.execute("SELECT token_hash,kind FROM collector_tokens").fetchone()) == ("hash", "collector")
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


# Laboratuvar kurulumu tekrarlandığında hedefin kapalı başlangıç ayarları veya sonraki değişiklikler bozulmaz.
def test_lab_target(app, client, monkeypatch, tmp_path):
    monkeypatch.setenv("PORTATLAS_DB", str(app.state.db_path))
    monkeypatch.setattr(lab_ie3300, "ROOT", tmp_path)
    (tmp_path / "lab").mkdir()
    (tmp_path / "lab/collector.ie3300.example.json").write_bytes((ROOT / "lab/collector.ie3300.example.json").read_bytes())
    lab_ie3300.main()
    target = client.get(URL).json()[0]
    assert not target["enabled"] and not target["auth_key_set"] and not target["priv_key_set"]
    assert target["switch_code"] == "PA-IE3300-01" and target["ignore_if_prefixes"] == ["Ap"]
    assert target["port_mode"] == "if_name" and target["uplink_ports"] == [10]
    save(client, URL + "/" + str(target["switch_id"]), version=1, enabled=True)
    lab_ie3300.main()
    assert client.get(URL).json()[0]["enabled"]
