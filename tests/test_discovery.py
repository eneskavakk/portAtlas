# Keşif ve mutabakat testleri: gözlem alımı kayıt değiştirmez, farklar kalem açar, kararlar mevcut kurallardan geçer.
from fastapi.testclient import TestClient
import pytest
from tests.test_core import app, login  # noqa: F401  (pytest fixture yeniden kullanımı)

STAMP = "2026-11-27T09:00:00+00:00"
CNC014, PRS003, CNC009 = "00:1B:44:11:3A:01", "00:1B:44:11:3A:02", "00:1B:44:11:3A:07"


@pytest.fixture
def c(app):
    with TestClient(app) as client:
        login(client)
        yield client


# Yönetici oturumuyla collector token'ı üretir.
def token(c, name="Hat 2 collector"):
    r = c.post("/api/discovery/tokens", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["token"]


# Demo SW-HAT2-01 için temel anlık görüntü: CNC-014 port 5 yerine 7'de, port 3 kapalı, port 9'da tanımsız cihaz, port 1 uplink.
def snapshot(**overrides):
    ports = [{"number": n, "oper_status": "up"} for n in range(1, 25)]
    ports[2]["oper_status"] = "down"
    ports[0]["uplink"] = True
    endpoints = [{"port": 7, "mac": "00-1b-44-11-3a-01", "ip": "192.168.20.41"},
                 {"port": 16, "mac": CNC009},
                 {"port": 9, "mac": "aabb.cc00.0009", "lldp_name": "laptop-x"}]
    endpoints += [{"port": 1, "mac": f"02:00:00:00:00:{n:02X}"} for n in range(6)]
    return {"switch_asset_code": "SW-HAT2-01", "source": "file", "collected_at": STAMP, "ports": ports, "endpoints": endpoints, **overrides}


# Bearer token ile gözlem gönderir.
def post_run(c, tok, body):
    return c.post("/api/discovery/runs", json=body, headers={"Authorization": f"Bearer {tok}"})


def open_items(c):
    return {i["kind"]: i for i in c.get("/api/discovery/overview").json()["items"] if i["status"] == "open"}


def test_ingest_opens_items_without_touching_records(c):
    before = c.get("/api/connections").json()
    r = post_run(c, token(c), snapshot())
    assert r.status_code == 201, r.text
    assert r.json()["opened"] == 3
    assert c.get("/api/connections").json() == before
    items = open_items(c)
    assert set(items) == {"moved", "unknown_device", "link_down"}
    moved = items["moved"]
    assert (moved["mac"], moved["port_number"], moved["recorded_port"], moved["device_code"]) == (CNC014, 7, 5, "CNC-014")
    assert items["unknown_device"]["mac"] == "AA:BB:CC:00:00:09" and items["unknown_device"]["lldp_name"] == "laptop-x"
    assert items["link_down"]["port_number"] == 3 and items["link_down"]["device_code"] == "PRS-003"
    # Uplink portundaki MAC'ler kalem açmaz.
    assert not any(i["port_number"] == 1 for i in items.values())
    sighting = c.get("/api/devices/1/passport").json()["sightings"][0]
    assert (sighting["switch_code"], sighting["port_number"], sighting["ip"]) == ("SW-HAT2-01", 7, "192.168.20.41")


def test_repeated_run_updates_and_cleared_condition_stays_open(c):
    tok = token(c)
    post_run(c, tok, snapshot())
    again = post_run(c, tok, snapshot()).json()
    assert (again["opened"], again["updated"], again["cleared"]) == (0, 3, 0)
    assert len(open_items(c)) == 3
    clean = snapshot(endpoints=[{"port": 5, "mac": CNC014}], ports=[{"number": n, "oper_status": "up"} for n in range(1, 25)])
    result = post_run(c, tok, clean).json()
    assert (result["opened"], result["cleared"]) == (0, 3)
    items = open_items(c)
    assert len(items) == 3 and not any(i["still_present"] for i in items.values())


def test_known_interface_without_connection_is_unrecorded(c):
    assert c.post("/api/interfaces", json={"device_id": 2, "name": "Ethernet-2", "mac": "00:1B:44:11:3A:22"}).status_code == 201
    post_run(c, token(c), snapshot(endpoints=[{"port": 10, "mac": "00:1B:44:11:3A:22"}], ports=[]))
    assert open_items(c)["unrecorded"]["interface_name"] == "Ethernet-2"


@pytest.mark.parametrize("override,status", [
    ({"switch_asset_code": "YOK-01"}, 404),
    ({"switch_asset_code": "CNC-014"}, 422),
    ({"endpoints": [{"port": 99, "mac": CNC014}]}, 422),
    ({"endpoints": [{"port": 2, "mac": "zz:zz"}]}, 422),
    ({"endpoints": [{"port": 2, "mac": CNC014, "ip": "999.1.1.1"}]}, 422),
    ({"collected_at": "2026-11-27T09:00:00"}, 422),
    ({"ports": [{"number": 2, "oper_status": "up"}, {"number": 2, "oper_status": "down"}]}, 422),
])
def test_invalid_snapshots_are_rejected(c, override, status):
    tok = token(c)
    assert post_run(c, tok, snapshot(**override)).status_code == status
    assert c.get("/api/discovery/overview").json()["items"] == []


def test_token_security(app, c):
    tok = token(c)
    listed = c.get("/api/discovery/overview").json()["tokens"]
    assert listed[0]["name"] == "Hat 2 collector" and "token_hash" not in listed[0] and "token" not in listed[0]
    # Oturum çerezi gözlem yazamaz; token oturum gerektiren uçlara erişemez.
    assert c.post("/api/discovery/runs", json=snapshot()).status_code == 401
    with TestClient(app) as anon:
        assert anon.get("/api/devices", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
        assert post_run(anon, tok, snapshot()).status_code == 201
        assert post_run(anon, "pa_col_yanlis", snapshot()).status_code == 401
    assert c.post(f"/api/discovery/tokens/{listed[0]['id']}/revoke").status_code == 200
    assert post_run(c, tok, snapshot()).status_code == 401
    assert c.post(f"/api/discovery/tokens/{listed[0]['id']}/revoke").status_code == 409


def test_technician_cannot_manage_tokens_or_decide(app, c):
    post_run(c, token(c), snapshot())
    item = open_items(c)["moved"]
    with TestClient(app) as tech:
        login(tech, "teknisyen")
        assert tech.get("/api/discovery/overview").json()["tokens"] == []
        assert tech.post("/api/discovery/tokens", json={"name": "Teknisyen"}).status_code == 403
        assert tech.post(f"/api/discovery/items/{item['id']}/decision", json={"decision": "dismiss", "reason": "Deneme", "version": 1}).status_code == 403


def test_accept_moved_uses_connection_rules_and_history(c):
    post_run(c, token(c), snapshot())
    item = open_items(c)["moved"]
    r = c.post(f"/api/discovery/items/{item['id']}/decision", json={"decision": "accept", "reason": "Sahada port 7 doğrulandı", "version": item["version"]})
    assert r.status_code == 200, r.text
    passport = c.get("/api/devices/1/passport").json()
    assert passport["connections"][0]["port_number"] == 7 and passport["connections"][0]["cable_label"] == "KBL-0087"
    assert passport["history"][0]["kind"] == "move" and f"#{item['id']}" in passport["history"][0]["reason"]
    assert c.get(f"/api/discovery/items/{item['id']}").json()["status"] == "accepted"
    again = c.post(f"/api/discovery/items/{item['id']}/decision", json={"decision": "dismiss", "reason": "Tekrar", "version": item["version"] + 1})
    assert again.status_code == 409


def test_failed_accept_changes_nothing(c):
    post_run(c, token(c), snapshot(endpoints=[{"port": 12, "mac": CNC014}], ports=[]))
    item = open_items(c)["moved"]
    before = c.get("/api/connections").json()
    r = c.post(f"/api/discovery/items/{item['id']}/decision", json={"decision": "accept", "reason": "Port 12'ye taşı", "version": item["version"]})
    assert r.status_code == 409 and "uygun değil" in r.json()["message"]
    assert c.get("/api/connections").json() == before
    assert c.get(f"/api/discovery/items/{item['id']}").json()["status"] == "open"


def test_accept_link_down_terminates_and_version_is_checked(c):
    post_run(c, token(c), snapshot())
    item = open_items(c)["link_down"]
    stale = c.post(f"/api/discovery/items/{item['id']}/decision", json={"decision": "accept", "reason": "Kablo sökülmüş", "version": item["version"] + 1})
    assert stale.status_code == 409
    assert c.post(f"/api/discovery/items/{item['id']}/decision", json={"decision": "accept", "reason": "Kablo sökülmüş", "version": item["version"]}).status_code == 200
    assert c.get("/api/devices/2/passport").json()["connections"] == []


def test_accept_unknown_device_creates_machine_interface_and_connection(c):
    post_run(c, token(c), snapshot())
    item = open_items(c)["unknown_device"]
    url = f"/api/discovery/items/{item['id']}/decision"
    base = {"decision": "accept", "reason": "Yeni test tezgâhı", "version": item["version"]}
    assert c.post(url, json={**base, "cable_id": 6}).status_code == 422
    r = c.post(url, json={**base, "cable_id": 6, "new_device": {"asset_code": "TST-001", "name": "Test Tezgâhı", "location_id": 4}})
    assert r.status_code == 200, r.text
    passport = c.get(f"/api/devices/{r.json()['device_id']}/passport").json()
    assert passport["interfaces"][0]["mac"] == "AA:BB:CC:00:00:09"
    assert passport["connections"][0]["port_number"] == 9


def test_dismiss_requires_reason(c):
    post_run(c, token(c), snapshot())
    item = open_items(c)["unknown_device"]
    url = f"/api/discovery/items/{item['id']}/decision"
    assert c.post(url, json={"decision": "dismiss", "reason": "", "version": item["version"]}).status_code == 422
    assert c.post(url, json={"decision": "dismiss", "reason": "Bakım laptopu, geçici", "version": item["version"]}).json()["status"] == "dismissed"
    # Aynı koşul yeniden görülürse yeni açık kalem oluşur; reddedilen kalem geçmişte kalır.
    assert post_run(c, token(c, "İkinci"), snapshot()).json()["opened"] == 1


def test_empty_or_partial_snapshot_does_not_clear_items(c):
    tok = token(c)
    post_run(c, tok, snapshot())
    assert post_run(c, tok, snapshot(ports=[], endpoints=[])).status_code == 422
    # Yalnızca port 2'nin durumu gelen görüntü, port 3'ün link_down kalemini temizlemez.
    post_run(c, tok, snapshot(ports=[{"number": 2, "oper_status": "up"}], endpoints=[]))
    assert open_items(c)["link_down"]["still_present"] == 1


# Collector'ın SNMP yürüyüş sonuçlarını ayrıştırması: uplink, öğrenilmemiş MAC, ARP ve LLDP eşleştirmesi.
def walks():
    q = "1.3.6.1.2.1.17.7.1.2.2.1"
    mac = lambda m: ".".join(str(int(x, 16)) for x in m.split(":"))  # noqa: E731
    return {
        "if_oper_status": [(f"1.3.6.1.2.1.2.2.1.8.{100 + n}", 1 if n != 2 else 2) for n in range(1, 5)],
        "if_name": [(f"1.3.6.1.2.1.31.1.1.1.1.{100 + n}", f"gi{n}") for n in range(1, 5)],
        "base_port_if_index": [(f"1.3.6.1.2.1.17.1.4.1.2.{n}", 100 + n) for n in range(1, 5)],
        "q_fdb_port": [(f"{q}.2.1.{mac(CNC014)}", 3), (f"{q}.2.1.{mac('AA:BB:CC:00:00:09')}", 4),
                       (f"{q}.2.1.{mac('02:00:00:00:00:01')}", 1), (f"{q}.2.1.{mac('0C:00:00:00:00:FF')}", 0)],
        "q_fdb_status": [(f"{q}.3.1.{mac(CNC014)}", 3), (f"{q}.3.1.{mac('AA:BB:CC:00:00:09')}", 3),
                         (f"{q}.3.1.{mac('02:00:00:00:00:01')}", 3), (f"{q}.3.1.{mac('0C:00:00:00:00:FF')}", 4)],
        "arp": [("1.3.6.1.2.1.4.22.1.2.101.192.168.20.41", bytes.fromhex("001B44113A01"))],
        "lldp_name": [("1.0.8802.1.1.2.1.4.1.1.9.0.3.1", "cnc-014")],
    }


def test_collector_builds_snapshot_from_snmp_tables():
    from collector.portatlas_collector import build_snapshot
    snap = build_snapshot({"asset_code": "SW-HAT2-01", "uplink_ports": [1]}, walks())
    assert [p["oper_status"] for p in snap["ports"]] == ["up", "down", "up", "up"] and snap["ports"][0]["uplink"]
    endpoints = {e["mac"]: e for e in snap["endpoints"]}
    assert set(endpoints) == {CNC014, "AA:BB:CC:00:00:09", "02:00:00:00:00:01"}  # switch'in kendi MAC'i (status=4) yok
    assert endpoints[CNC014] == {"port": 3, "mac": CNC014, "ip": "192.168.20.41", "lldp_name": "cnc-014"}
    named = build_snapshot({"asset_code": "X", "port_mode": "if_name", "port_map": {"4": 9}}, walks())
    assert [p["number"] for p in named["ports"]] == [1, 2, 3, 9]


def test_collector_snapshot_is_accepted_by_api(c):
    from collector.portatlas_collector import build_snapshot
    snap = build_snapshot({"asset_code": "SW-HAT2-01", "uplink_ports": [1]}, walks())
    r = post_run(c, token(c), {**snap, "source": "snmp"})
    assert r.status_code == 201, r.text
    assert {"moved", "unknown_device"} <= set(open_items(c))


def test_collector_cli_dry_run_reads_file(capsys):
    from collector.portatlas_collector import main
    assert main(["--from-file", "collector/samples/sw-hat2-01.json", "--dry-run"]) == 0
    assert '"switch_asset_code": "SW-HAT2-01"' in capsys.readouterr().out


# Uyuşmazlıksız çalışma da durumları, MAC öğrenilmeyen portu ve tüm uplink gözlemlerini saklar.
def test_history_without_discrepancies(c):
    tok = token(c)
    url = "/api/discovery/runs"
    assert c.get(url).json()["runs"] == []
    body = snapshot(ports=[{"number": 1, "oper_status": "up", "uplink": True},
                           {"number": 5, "oper_status": "up"}, {"number": 8, "oper_status": "down"},
                           {"number": 9, "oper_status": "unknown"}],
                    endpoints=[{"port": 5, "mac": CNC014, "ip": "192.0.2.45", "lldp_name": "device-A"},
                               {"port": 1, "mac": "02:00:00:00:00:01"}, {"port": 1, "mac": "02:00:00:00:00:02"}])
    first = post_run(c, tok, body).json()
    assert first["opened"] == 0 and not open_items(c)
    before = c.get(url + "/" + str(first["run_id"])).json()
    assert [p["port_number"] for p in before["ports"]] == [1, 5, 8, 9]
    uplink, connected, down, unknown = before["ports"]
    assert uplink["uplink"] and len(uplink["endpoints"]) == 2
    assert down["oper_status"] == "down" and down["endpoints"] == []
    assert unknown["oper_status"] == "unknown"
    device = connected["endpoints"][0]
    assert (device["ip"], device["lldp_name"], device["current_devices"][0]["asset_code"]) == ("192.0.2.45", "device-A", "CNC-014")
    later = post_run(c, tok, snapshot(ports=[], endpoints=[{"port": 7, "mac": CNC014}])).json()
    detail = c.get(url + "/" + str(later["run_id"])).json()
    assert len(detail["ports"]) == 1
    port = detail["ports"][0]
    assert port["port_number"] == 7 and port["oper_status"] is None and port["uplink"] is None
    assert c.get(url + "/" + str(first["run_id"])).json() == before


# Yeni bir çalışma geldiğinde sayfalanan geçmişte kayıt atlanmaz veya yinelenmez.
def test_history_paging_and_switch_filter(c):
    tok = token(c)
    url = "/api/discovery/runs"
    ids = [post_run(c, tok, snapshot(ports=[{"number": 5, "oper_status": "up"}], endpoints=[])).json()["run_id"] for _ in range(12)]
    first = c.get(url).json()
    assert first["pages"] == 2 and first["total"] == 12
    post_run(c, tok, snapshot(switch_asset_code="SW-HAT3-01", ports=[{"number": 1, "oper_status": "up"}], endpoints=[]))
    second = c.get(url, params={"page": 2, "anchor": first["anchor"]}).json()
    assert [r["id"] for r in first["runs"] + second["runs"]] == ids[::-1]
    assert c.get(url + "?switch_id=6").json()["total"] == 1
    assert c.get(url + "?page=0").status_code == 422
    assert c.get(url + "/99999").status_code == 404


# Geçmişi teknisyen de görür, collector kimliği okuma yetkisi vermez.
def test_history_permissions(app, c):
    tok = token(c)
    run_id = post_run(c, tok, snapshot()).json()["run_id"]
    with TestClient(app) as viewer:
        paths = ["/api/discovery/runs", f"/api/discovery/runs/{run_id}"]
        for path in paths:
            assert viewer.get(path, headers={"Authorization": f"Bearer {tok}"}).status_code == 401
        login(viewer, "teknisyen")
        for path in paths:
            response = viewer.get(path)
            assert response.status_code == 200
            assert not any(field in response.text for field in [tok, "token_id", "token_hash", "auth_key", "priv_key"])


def test_vlan_topology_is_scoped_to_latest_observation(c):
    tok = token(c)
    members = [{"id": vid, "name": name, "tagged": True} for vid, name in [(10, "Üretim"), (20, "Bakım")]]
    port = {"number": 1, "oper_status": "up", "uplink": True, "vlan": {"mode": "trunk", "members": members}}
    body = snapshot(ports=[port], endpoints=[])
    run = post_run(c, tok, body).json()["run_id"]
    assert c.get("/api/network").json()[0]["ports"][0]["vlan"] == port["vlan"]
    assert post_run(c, tok, snapshot(ports=[{"number": 1, "oper_status": "up"}], endpoints=[])).status_code == 201
    assert c.get("/api/network").json()[0]["ports"][0]["vlan"] is None
    assert c.get(f"/api/discovery/runs/{run}").json()["ports"][0]["vlan"] == port["vlan"]
    for mode, ids, tagged in [("access", [10, 20], False), ("trunk", [10, 10], True),
                              ("access", [0], False), ("trunk", [4095], True), ("access", [10], True)]:
        port["vlan"] = {"mode": mode, "members": [{"id": n, "tagged": tagged} for n in ids]}
        assert post_run(c, tok, body).status_code == 422


# CNC-014'ün port 5'ten 7'ye taşındığı görüntü; eski port istenirse kapalıdır.
def move_snapshot(old_port="down", seen=True):
    return snapshot(ports=[{"number": 5, "oper_status": old_port}, {"number": 7, "oper_status": "up"}],
                    endpoints=[{"port": 7, "mac": CNC014}] if seen else [])


def accept(c, item, **extra):
    return c.post(f"/api/discovery/items/{item['id']}/decision", json={"decision": "accept", "reason": "Sahada kontrol edildi", "version": item["version"], **extra})


# Port değişimi tek kalem açar; cihaz sonraki taramada sessiz kalsa da kopuk bağlantı kalemi eklenmez.
def test_move_opens_single_item(c):
    tok = token(c)
    assert post_run(c, tok, move_snapshot()).json()["opened"] == 1
    assert post_run(c, tok, move_snapshot(seen=False)).json()["opened"] == 0
    assert set(open_items(c)) == {"moved"}
    assert accept(c, open_items(c)["moved"]).status_code == 200
    assert open_items(c) == {}
    assert post_run(c, tok, move_snapshot()).json()["opened"] == 0


# Kablo sökülüyken açılmış kopuk bağlantı kalemi, taşıma kabul edilince kendiliğinden kapanır; ilgisiz kalem açık kalır.
def test_accepting_move_closes_earlier_link_down(c):
    tok = token(c)
    first = snapshot(ports=[{"number": 3, "oper_status": "down"}, {"number": 5, "oper_status": "down"}], endpoints=[])
    assert post_run(c, tok, first).json()["opened"] == 2
    post_run(c, tok, move_snapshot())
    down = next(i for i in c.get("/api/discovery/overview").json()["items"] if i["kind"] == "link_down" and i["port_number"] == 5)
    moved = open_items(c)["moved"]
    assert accept(c, moved).status_code == 200
    closed = c.get(f"/api/discovery/items/{down['id']}").json()
    assert closed["status"] == "accepted" and f"#{moved['id']}" in closed["decision_reason"]
    own = c.get(f"/api/discovery/items/{moved['id']}").json()
    assert own["decision_reason"] == "Sahada kontrol edildi" and own["version"] == moved["version"] + 1
    assert [i["port_number"] for i in open_items(c).values()] == [3]


# Ret kaydı değiştirmez: bağlantı hâlâ kopuksa sonraki tarama kopuk bağlantı kalemini açar.
def test_dismissed_move_does_not_hide_link_down(c):
    tok = token(c)
    post_run(c, tok, move_snapshot())
    item = open_items(c)["moved"]
    assert c.post(f"/api/discovery/items/{item['id']}/decision", json={"decision": "dismiss", "reason": "Geçici", "version": item["version"]}).status_code == 200
    post_run(c, tok, move_snapshot(seen=False))
    assert set(open_items(c)) == {"link_down"}


# Bağlantılar ekranından yapılan taşıma da aynı bağlantının kalemlerini kapatır.
def test_manual_change_closes_stale_items(c):
    post_run(c, token(c), move_snapshot())
    current = c.get("/api/devices/1/passport").json()["connections"][0]
    port = next(p for p in c.get(f"/api/switches/{current['switch_id']}/ports").json()["ports"] if p["number"] == 7)
    r = c.post("/api/connection-changes", json={"kind": "move", "interface_id": current["interface_id"], "expected_connection_id": current["id"],
               "port_id": port["id"], "cable_id": current["cable_id"], "reason": "Elle taşındı", "request_key": "8d2f6f0e-6f0f-4b43-9f6f-0d8a5c1e7a11"})
    assert r.status_code in (200, 201), r.text
    assert open_items(c) == {}


# Kaydedilmeden önce iki portta görülen cihazın diğer tanımsız kalemi de kapanır.
def test_registering_device_closes_duplicate_unknown_items(c):
    tok, mac = token(c), "AA:BB:CC:00:00:09"
    for port in (9, 10):
        post_run(c, tok, snapshot(ports=[{"number": port, "oper_status": "up"}], endpoints=[{"port": port, "mac": mac}]))
    item = open_items(c)
    items = [i for i in c.get("/api/discovery/overview").json()["items"] if i["status"] == "open"]
    assert len(items) == 2 and set(item) == {"unknown_device"}
    latest = next(i for i in items if i["port_number"] == 10)
    assert accept(c, latest, cable_id=6, new_device={"asset_code": "TST-901", "name": "Test", "location_id": 4}).status_code == 200
    assert open_items(c) == {}
