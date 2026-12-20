"""Ağ demosunun tekrarlanabilirliği, gerçek ayarlarla ayrımı ve örnek ölçümleri."""
import pytest

from backend.db.database import closing_connection, transaction
from backend.services.port_health import network
from backend.services.scan_targets import targets
from scripts import lab_ie3300
from scripts.network_demo import add_measurements, seed_network


def test_full_factory_and_inactive_lab(tmp_path, monkeypatch):
    # Yerel profil mevcut olsa bile çevrimdışı demo örnek dosyayı kullanmalı.
    lab = tmp_path / "lab"
    lab.mkdir()
    name = "collector.ie3300.example.json"
    (lab / name).write_bytes((lab_ie3300.ROOT / "lab" / name).read_bytes())
    (lab / "collector.ie3300.json").write_text("must not read")
    monkeypatch.setattr(lab_ie3300, "ROOT", tmp_path)
    path = tmp_path / "demo.db"
    seed_network(path)
    with closing_connection(path) as db:
        by_code = {s["asset_code"]:s for s in network(db)}
        assert len(by_code) == 15
        lab_switch = by_code["PA-IE3300-01"]
        assert len(lab_switch["ports"]) == 10 and lab_switch["run_id"] is None
        target, = targets(db)
        assert target["switch_id"] == lab_switch["id"] and target["snmp_user"] == "portatlas-ro"
        assert not any(target[k] for k in ("enabled","port_control","auth_key_set","priv_key_set"))
        assert not (lab / "collector-token.txt").exists()
        assert db.execute("SELECT count(*) FROM discovery_runs WHERE source='file'").fetchone()[0] == 336
        assert db.execute("SELECT count(*) FROM port_observations").fetchone()[0] == 6576
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert by_code["SW-HAT2-01"]["ports"][4]["health"]["delta"]["fcs"] == 139
        states = {p["health"]["state"] for s in by_code.values() for p in s["ports"]}
        assert {"warning","critical","watch","reset","discard","partial","stable"} <= states
        assert sum(p["device_type"]=="switch" for p in by_code["SW-CORE-01"]["ports"]) == 11
        assert db.execute("SELECT 1 FROM reconciliation_items WHERE kind='moved'").fetchone()


def test_network_demo_guards(tmp_path):
    path = tmp_path / "demo.db"
    seed_network(path)
    with pytest.raises(SystemExit):
        seed_network(path)
    with closing_connection(path) as db, transaction(db):
        add_measurements(db, 1, include_base=True)
        assert db.execute("SELECT count(*) FROM discovery_runs").fetchone()[0] == 336
        db.execute("DELETE FROM settings WHERE key='demo'")
        with pytest.raises(SystemExit):
            add_measurements(db, 1)


def test_vlan_memberships_and_existing_mock_backfill(tmp_path):
    from scripts.seed_vlan import seed_vlan
    path = tmp_path / "factory.db"
    seed_network(path)
    with closing_connection(path) as db:
        switches = network(db)
        affected = [s for s in switches if any(p["vlan"] for p in s["ports"])]
        by_code = {s["asset_code"]: s for s in affected}
        assert len(by_code) == 12 and "PA-IE3300-01" not in by_code
        core = {p["neighbor"]: p["vlan"] for p in by_code["SW-CORE-01"]["ports"] if p["vlan"]}
        assert len(core) == 11
        assert [v["id"] for v in core["SW-MON1-01"]["members"]] == [10, 20, 30, 40]
        for code, trunk in core.items():
            ports = by_code[code]["ports"]
            uplink, = [p for p in ports if p["uplink"]]
            assert uplink["vlan"] == trunk and trunk["mode"] == "trunk"
            assert all(v["tagged"] for v in trunk["members"])
            access_ids = set()
            for port in ports:
                if port["uplink"]:
                    continue
                if port["ip"] or port["endpoints"]:
                    assert port["vlan"]
                if port["vlan"]:
                    member, = port["vlan"]["members"]
                    assert not member["tagged"]
                    access_ids.add(member["id"])
                    for ip in [port["ip"], *(e["ip"] for e in port["endpoints"])]:
                        if ip:
                            assert ip.startswith(f"192.168.{member['id']}.")
            assert access_ids == {v["id"] for v in trunk["members"]}
        memberships = {p["number"]: (p["vlan"]["mode"], [v["id"] for v in p["vlan"]["members"]])
                       for p in by_code["SW-BOYA-01"]["ports"] if p["vlan"]}
        assert memberships == {2: ("access", [10]), 3: ("access", [10]), 5: ("access", [20]),
                               6: ("access", [20]), 15: ("trunk", [10, 20])}
        assert db.execute("SELECT count(*) FROM port_observations WHERE vlan_json IS NOT NULL").fetchone()[0] == 77 * 24
        # İlk sürümde yalnızca boyahane üyelikleri vardı ve FRN-002 eski IP bloğundaydı.
        db.execute("""UPDATE port_observations SET vlan_json=NULL WHERE run_id NOT IN
            (SELECT id FROM discovery_runs WHERE switch_id=?)""", (by_code["SW-BOYA-01"]["id"],))
        for table in ("network_interfaces", "endpoint_observations", "interface_sightings"):
            db.execute(f"UPDATE {table} SET ip='192.168.20.151' WHERE ip='192.168.10.151'")
    assert seed_vlan(path) == 11 * 24
    assert seed_vlan(path) == 0
    with closing_connection(path) as db:
        assert network(db) == switches
        assert db.execute("SELECT count(*) FROM interface_sightings WHERE ip='192.168.10.151'").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM endpoint_observations WHERE ip='192.168.10.151'").fetchone()[0] == 24
        db.execute("DELETE FROM settings WHERE key='demo'")
    with pytest.raises(SystemExit):
        seed_vlan(path)
