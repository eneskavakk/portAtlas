# Port açma/kapatma testlerinde gerçek switch'e SET gönderilmez; SNMP katmanı taklit edilir.
from fastapi.testclient import TestClient
from backend.db.database import closing_connection, transaction
from backend.services import port_control
from collector.portatlas_collector import if_index_for_port
from tests.test_core import app, login, client  # noqa: F401
from tests.test_discovery import walks
from tests.test_scanner import CONFIG, SW, URL, save

WRITE = {"port_control": True, "write_user": "test-rw", "write_auth_key": "fakeWAuth9", "write_priv_key": "fakeWPriv9"}
PORT = SW + "/ports/3/admin"


# Sahte SET, sunucunun yazma kullanıcısını ve çözülmüş yazma anahtarlarını kullandığını doğrular.
def fake_set(calls, admin=None, error=None):
    async def run(switch, number, enable, auth_key, priv_key):
        assert switch["snmp"]["user"] == "test-rw" and auth_key == WRITE["write_auth_key"] and priv_key == WRITE["write_priv_key"]
        calls.append((number, enable))
        if error:
            raise error
        return {"if_index": 100 + number, "admin_status": admin or ("up" if enable else "down"), "oper_status": "down"}
    return run


# Ön panel numarası, taramadaki eşleme kurallarıyla ifIndex'e çevrilir.
def test_if_index_mapping():
    assert if_index_for_port({}, walks(), 3) == 103
    assert if_index_for_port({"port_mode": "if_name", "port_map": {"4": 9}}, walks(), 9) == 104
    assert if_index_for_port({}, walks(), 7) is None
    assert if_index_for_port({"ignore_if_prefixes": ["gi"]}, walks(), 3) is None


# Yazma yetkisi ayrı kullanıcı ve iki anahtar ister; anahtarlar yanıtlara ve günlüğe düşmez.
def test_write_user_validation_and_secrets(app, client):
    assert client.put(SW, json=CONFIG | {"port_control": True}).status_code == 422
    assert client.put(SW, json=CONFIG | WRITE | {"write_user": CONFIG["snmp_user"]}).status_code == 422
    assert client.put(SW, json=CONFIG | WRITE | {"write_priv_key": "short"}).status_code == 422
    saved = save(client, **WRITE)
    assert saved["port_control"] and saved["write_auth_key_set"] and saved["write_priv_key_set"]
    kept = save(client, version=saved["version"], **WRITE | {"write_auth_key": "", "write_priv_key": ""})
    assert kept["write_auth_key_set"] and kept["port_control"]
    with closing_connection(app.state.db_path) as db:
        history = str([tuple(r) for r in db.execute("SELECT * FROM audit_events")])
    output = str(saved) + str(kept) + client.get(URL).text + history
    assert WRITE["write_auth_key"] not in output and WRITE["write_priv_key"] not in output


# Başarılı kapatma kaydedilir, geçmişte görünür ve denetim günlüğüne gerekçeyle yazılır.
def test_disable_and_enable(app, client, monkeypatch):
    save(client, **WRITE)
    calls = []
    monkeypatch.setattr(port_control, "set_port_admin", fake_set(calls))
    result = client.post(PORT, json={"enabled": False, "reason": "Yetkisiz cihaz takıldı"})
    assert result.status_code == 200, result.text
    assert result.json() | {"id": 0} == {"id": 0, "port": 3, "action": "disable", "if_index": 103, "admin_status": "down", "oper_status": "down"}
    assert client.post(PORT, json={"enabled": True, "reason": "Saha kontrolü tamam"}).status_code == 200
    assert calls == [(3, False), (3, True)]
    actions = client.get(SW + "/port-actions").json()
    assert [(a["action"], a["status"]) for a in actions] == [("enable", "ok"), ("disable", "ok")]
    assert actions[1]["reason"] == "Yetkisiz cihaz takıldı"
    with closing_connection(app.state.db_path) as db:
        audits = [r[0] for r in db.execute("SELECT action FROM audit_events WHERE entity_type='switch_port_admin' ORDER BY id")]
    assert audits == ["port_disable", "port_enable"]


# Switch paneli kapatılan portu gösterir; başarısız deneme durumu değiştirmez, açma veya sonraki taramada görülen bağlantı temizler.
def test_switch_panel_shows_disabled_port(app, client, monkeypatch):
    switch_id = save(client, **WRITE)["switch_id"]

    def closed():
        return {p["number"]: p["admin_disabled"] for p in client.get(f"/api/switches/{switch_id}/ports").json()["ports"] if p["admin_disabled"]}

    def send(enabled, **kwargs):
        monkeypatch.setattr(port_control, "set_port_admin", fake_set([], **kwargs))
        return client.post(PORT, json={"enabled": enabled, "reason": "Bakım"}).status_code

    def scan(status, stamp):
        with closing_connection(app.state.db_path) as db, transaction(db):
            token = db.execute("""INSERT INTO collector_tokens(name,token_hash,created_by,created_at)
                VALUES ('test',?,1,?)""", (stamp, stamp)).lastrowid
            run = db.execute("""INSERT INTO discovery_runs(token_id,switch_id,source,collected_at,received_at)
                VALUES (?,?,'snmp',?,?)""", (token, switch_id, stamp, stamp)).lastrowid
            db.execute("INSERT INTO port_observations(run_id,port_number,oper_status) VALUES (?,3,?)", (run, status))

    assert closed() == {}
    assert send(False) == 200
    assert list(closed()) == [3] and closed()[3]["reason"] == "Bakım" and closed()[3]["actor_name"]
    assert send(True, error=TimeoutError()) == 502 and list(closed()) == [3]
    assert send(True) == 200 and closed() == {}
    assert send(False, error=TimeoutError()) == 502 and closed() == {}
    assert send(False) == 200
    scan("up", "2000-01-01T00:00:00+00:00")
    scan("down", "2999-01-01T00:00:00+00:00")
    assert list(closed()) == [3]
    scan("up", "2999-01-02T00:00:00+00:00")
    assert closed() == {}


# Port kontrolü kapalı hedef, uplink kapatma, kayıtsız port ve eksik gerekçe switch'e hiç istek göndermez.
def test_guards(client, monkeypatch):
    calls = []
    monkeypatch.setattr(port_control, "set_port_admin", fake_set(calls))
    assert client.post(PORT, json={"enabled": False, "reason": "deneme"}).status_code == 404
    saved = save(client)
    assert client.post(PORT, json={"enabled": False, "reason": "deneme"}).json()["code"] == "port_control_disabled"
    save(client, version=saved["version"], **WRITE)
    uplink = client.post(SW + "/ports/1/admin", json={"enabled": False, "reason": "deneme"})
    assert uplink.status_code == 422 and uplink.json()["code"] == "uplink_protected"
    assert client.post(SW + "/ports/99/admin", json={"enabled": False, "reason": "deneme"}).status_code == 404
    assert client.post(PORT, json={"enabled": False, "reason": ""}).status_code == 422
    assert calls == []
    assert client.post(SW + "/ports/1/admin", json={"enabled": True, "reason": "Uplink geri açılıyor"}).status_code == 200


# Switch reddi ve doğrulanamayan durum hata olarak döner ve başarısız deneme olarak kaydedilir.
def test_failures_are_recorded(client, monkeypatch):
    save(client, **WRITE)
    monkeypatch.setattr(port_control, "set_port_admin", fake_set([], error=PermissionError("noAccess fakeWAuth9")))
    denied = client.post(PORT, json={"enabled": False, "reason": "deneme"})
    assert denied.status_code == 502 and denied.json()["code"] == "snmp_denied" and "fakeWAuth9" not in denied.text
    monkeypatch.setattr(port_control, "set_port_admin", fake_set([], admin="up"))
    assert client.post(PORT, json={"enabled": False, "reason": "deneme"}).json()["code"] == "unverified"
    monkeypatch.setattr(port_control, "set_port_admin", fake_set([], error=TimeoutError()))
    assert client.post(PORT, json={"enabled": False, "reason": "deneme"}).json()["code"] == "snmp_error"
    actions = client.get(SW + "/port-actions").json()
    assert [a["status"] for a in actions] == ["error"] * 3 and all("fakeWAuth9" not in str(a) for a in actions)


# Teknisyen geçmişi okuyabilir, portu açıp kapatamaz.
def test_technician_cannot_change_ports(app, client, monkeypatch):
    save(client, **WRITE)
    monkeypatch.setattr(port_control, "set_port_admin", fake_set([]))
    with TestClient(app) as tech:
        login(tech, "teknisyen")
        assert tech.post(PORT, json={"enabled": False, "reason": "deneme"}).status_code == 403
        assert tech.get(SW + "/port-actions").status_code == 200
