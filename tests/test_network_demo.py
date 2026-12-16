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
