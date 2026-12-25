"""DoS tespiti: hız hesabı, eşikler, alarm yaşam döngüsü ve yetkiler. Ağa hiçbir istek gönderilmez."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest

from backend.services.dos import evaluate
from collector.portatlas_collector import OIDS, build_snapshot
from tests.test_core import app, client, login  # noqa: F401
from tests.test_discovery import post_run, snapshot, token, walks

ZERO = {f"{side}_{kind}": 0 for side in ("rx", "tx") for kind in ("unicast", "multicast", "broadcast", "octets")}


def judge(delta, seconds=60, history=(), **options):
    speed = options.pop("speed", 1000)
    return evaluate({**ZERO, **delta, "speed_mbps": speed}, ZERO, seconds, history, **options)


def calm(count=5, pps=100):
    return [{"rx_pps": pps, "tx_pps": pps, "rx_broadcast": 1, "tx_broadcast": 1, "rx_mbps": .5, "tx_mbps": .5}] * count


def test_collector_reads_traffic_counters():
    raw = walks()
    raw["rx_octets"] = [(OIDS["rx_octets"] + ".103", 9_000_000_000)]
    raw["tx_unicast"] = [(OIDS["tx_unicast"] + ".103", 42)]
    ports = build_snapshot({"asset_code": "SW", "port_mode": "if_name", "port_map": {"3": 8}}, raw)["ports"]
    assert ports[2]["counters"] == {"rx_octets": 9_000_000_000, "tx_unicast": 42, "if_index": 103}


def test_states_without_a_usable_rate():
    assert evaluate({}, {}, 60)["state"] == "missing"
    assert evaluate(ZERO, None, 0)["state"] == "baseline"
    assert judge({"rx_unicast": 10**9}, seconds=5)["state"] == "short"
    assert evaluate(ZERO, {**ZERO, "rx_unicast": 7}, 60)["state"] == "reset"
    assert evaluate({**ZERO, "uptime": 1}, {**ZERO, "uptime": 9}, 60)["state"] == "reset"
    # Eski collector yalnızca gelen paket sayaçlarını gönderir; eksik sayaç sıfır sayılmaz.
    old = {k: 0 for k in ("rx_unicast", "rx_multicast", "rx_broadcast")}
    result = evaluate({**old, "rx_unicast": 600}, old, 60)
    assert result["rates"] == {"rx_pps": 10.0, "rx_broadcast": 0.0} and result["state"] == "learning"


@pytest.mark.parametrize("side,role", [("rx", "source"), ("tx", "target")])
def test_small_packet_flood_is_critical_at_once(side, role):
    result = judge({f"{side}_unicast": 20_000 * 60, f"{side}_octets": 20_000 * 60 * 64})
    assert result["state"] == "alert"
    assert (result["signals"][0]["kind"], result["signals"][0]["role"], result["signals"][0]["severity"]) == ("flood", role, "critical")
    assert result["rates"][f"{side}_mbps"] == 10.24


def test_broadcast_storm_marks_only_the_sending_port():
    assert judge({"rx_broadcast": 2000 * 60, "rx_octets": 2000 * 60 * 64})["signals"][0]["kind"] == "broadcast"
    # Switch broadcast'i bütün portlara kopyalar: alan port kaynak veya flood hedefi sayılmaz.
    assert judge({"tx_broadcast": 20_000 * 60, "tx_octets": 20_000 * 60 * 64}, history=calm())["state"] == "normal"


def test_large_transfer_needs_a_second_sample():
    copy = {"rx_unicast": 80_000 * 60, "rx_octets": 80_000 * 60 * 1400}
    first = judge(copy, history=calm())
    assert first["state"] == "watch" and [s["kind"] for s in first["signals"]] == ["saturation", "surge"]
    assert judge(copy, history=calm(), was_raised=True)["state"] == "alert"
    # Kabul edilmiş seviye alarm üretmez, onun belirgin üstü yine üretir.
    accepted = {"rx_pps": 80_000, "rx_mbps": 896}
    assert judge(copy, history=calm(), accepted=accepted)["state"] == "normal"
    assert judge({"rx_unicast": 200_000 * 60, "rx_octets": 200_000 * 60 * 64}, accepted=accepted)["state"] == "alert"


def test_busy_port_is_compared_with_its_own_normal():
    small = {"rx_unicast": 9000 * 60, "rx_octets": 9000 * 60 * 100}
    assert judge(small, history=calm(pps=8000))["state"] == "normal"
    assert judge(small, history=calm(pps=100))["state"] == "alert"


# Port 5 (CNC-014) için birer dakika arayla sayaç gönderir ve ekran verisini döndürür.
class Feed:
    def __init__(self, c):
        self.c, self.key, self.minute = c, token(c), 0
        self.start, self.count = datetime.now(timezone.utc) - timedelta(hours=2), dict(ZERO)

    def send(self, pps, size=500, port=5):
        self.count["rx_unicast"] += pps * 60
        self.count["rx_octets"] += pps * 60 * size
        stamp = (self.start + timedelta(minutes=self.minute)).isoformat()
        self.minute += 1
        r = post_run(self.c, self.key, snapshot(collected_at=stamp, endpoints=[],
                     ports=[{"number": port, "oper_status": "up", "counters": {**self.count, "speed_mbps": 1000}}]))
        assert r.status_code == 201, r.text
        return self.c.get("/api/dos").json()

    def calm(self, times=7):
        for _ in range(times):
            data = self.send(50)
        return data


def decide(c, alert, decision, **extra):
    return c.post(f"/api/dos/alerts/{alert['id']}/decision",
                  json={"decision": decision, "reason": "Sahada kontrol edildi", "version": alert["version"], **extra})


def test_alert_lifecycle_and_incident(client):
    feed = Feed(client)
    data = feed.calm()
    assert data["alerts"] == [] and data["ports"][0]["traffic"]["state"] == "normal"
    alert = feed.send(30_000, 64)["alerts"][0]
    assert (alert["kind"], alert["role"], alert["port_number"], alert["device_code"], alert["active"]) == ("flood", "source", 5, "CNC-014", 1)
    assert alert["can_disable"] is False
    assert client.get("/api/dashboard").json()["dos_alerts"] == 1
    # Süren saldırı yeni alarm açmaz, tepe değeri günceller; açık form sürüm yüzünden eskimez.
    after = feed.send(60_000, 64)["alerts"]
    assert len(after) == 1 and after[0]["peak"]["rx_pps"] == 60_000 and after[0]["version"] == alert["version"]
    # Trafik normale dönse de alarm karar bekler.
    after = feed.send(50)["alerts"]
    assert len(after) == 1 and after[0]["active"] == 0
    result = decide(client, alert, "attack")
    assert result.status_code == 200, result.text
    incident = client.get(f"/api/incidents/{result.json()['incident_id']}").json()
    assert "DoS" in incident["incident"]["title"] and incident["incident"]["priority"] == "high" and incident["incident"]["device_id"] == 1
    assert decide(client, alert, "attack").status_code == 409
    # Arıza açıkken aynı saldırı ikinci alarm üretmez.
    data = feed.send(30_000, 64)
    assert data["alerts"] == [] and data["closed"][0]["active"] == 1
    points = client.get(f"/api/dos/ports/{data['ports'][0]['id']}").json()
    assert len(points) == feed.minute and points[-1]["rates"]["rx_pps"] == 30_000 and "rates" not in points[0]


def test_expected_traffic_is_learned_and_false_alarm_is_not(client):
    feed = Feed(client)
    feed.calm()
    assert feed.send(20_000, 1200)["alerts"] == []
    alert = feed.send(20_000, 1200)["alerts"][0]
    assert (alert["kind"], alert["severity"]) == ("surge", "warning")
    assert decide(client, alert, "expected").status_code == 200
    feed.send(50)
    feed.send(20_000, 1200)
    assert feed.send(20_000, 1200)["alerts"] == []
    # Kabul edilen seviye gerçek bir flood'u gizlemez.
    alert = feed.send(90_000, 64)["alerts"][0]
    assert alert["severity"] == "critical"
    assert decide(client, alert, "false_alarm").status_code == 200
    assert feed.send(90_000, 64)["alerts"] == []
    feed.send(50)
    assert len(feed.send(90_000, 64)["alerts"]) == 1


def test_warning_becomes_critical_and_stale_form_is_rejected(client):
    feed = Feed(client)
    feed.calm()
    feed.send(20_000, 1200)
    alert = feed.send(20_000, 1200)["alerts"][0]
    worse = feed.send(90_000, 64)["alerts"][0]
    assert worse["id"] == alert["id"] and worse["severity"] == "critical" and worse["kind"] == "flood"
    assert decide(client, alert, "false_alarm").status_code == 409
    assert decide(client, worse, "false_alarm").status_code == 200


def test_access_rules(app):
    with TestClient(app) as c:
        assert c.get("/api/dos").status_code == 401
        login(c)
        feed = Feed(c)
        feed.calm(2)
        alert = feed.send(30_000, 64)["alerts"][0]
        assert decide(c, alert, "attack", reason="x").status_code == 422
        assert decide(c, {**alert, "id": 999}, "attack").status_code == 404
        login(c, "teknisyen")
        assert c.get("/api/dos").status_code == 200
        assert decide(c, alert, "attack").status_code == 403
        assert c.get("/api/dos/ports/99999").status_code == 404


def test_dummy_records_only_touch_demo_switches(tmp_path):
    from backend.db.database import closing_connection, transaction
    from backend.services import dos
    from scripts.dos_demo import add_traffic
    from scripts.network_demo import seed_network
    path = tmp_path / "demo.db"
    seed_network(path)
    states = "SELECT id,json_extract(health_json,'$.state') FROM port_observations ORDER BY id"
    with closing_connection(path) as db:
        before = [tuple(r) for r in db.execute(states)]
        # Tarama hedefi olan switch gerçek kabul edilir ve atlanır.
        db.execute("""INSERT INTO scan_targets(switch_id,host,snmp_user,auth_protocol,priv_protocol,port_mode,created_by,created_at,updated_at)
            SELECT id,'192.0.2.9','x','SHA256','AES128','if_name',1,'t','t' FROM devices WHERE asset_code='SW-LOJ-01'""")
        with transaction(db):
            add_traffic(db)
        assert [tuple(r) for r in db.execute(states)] == before
        view = dos.overview(db)
        found = {(a["switch_code"], a["kind"], a["role"], a["active"]) for a in view["alerts"]}
        assert found == {("SW-HAT1-01", "flood", "source", 1), ("SW-HAT1-01", "flood", "target", 1), ("SW-MON2-01", "broadcast", "source", 0)}
        assert {(a["switch_code"], a["decision"]) for a in view["closed"]} == {("SW-HAT4-01", "expected"), ("SW-HAT5-02", "false_alarm")}
        assert not db.execute("""SELECT 1 FROM port_observations o JOIN discovery_runs r ON r.id=o.run_id JOIN devices s ON s.id=r.switch_id
            WHERE s.asset_code='SW-LOJ-01' AND o.counters_json LIKE '%tx_octets%'""").fetchone()
        with pytest.raises(SystemExit):
            add_traffic(db)
