"""Temsili fabrika ve salt okunur laboratuvar profili. Hiçbir cihaza istek göndermez."""
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets

from backend.db.database import closing_connection, now, transaction
from backend.discovery_schemas import RunInput
from backend.security import token_hash
from backend.services.discovery import ingest_run
from scripts.lab_ie3300 import add_profile
from scripts.manage import seed_demo
from scripts.seed_mock import SWITCHES, seed_mock
from scripts.seed_ot import seed_ot
from scripts.seed_vlan import apply_demo_vlans

SAMPLES = 24
SCENARIOS = {
    "SW-HAT1-01": "warning", "SW-HAT1-02": "reset", "SW-HAT2-02": "alignment",
    "SW-HAT3-01": "discard", "SW-HAT4-01": "flap", "SW-HAT5-01": "recovery",
    "SW-HAT5-02": "partial", "SW-MON1-01": "moved", "SW-MON2-01": "down",
    "SW-LOJ-01": "unknown", "SW-BOYA-01": "input", "SW-KK-01": "speed",
}


def counters(scenario, i, active):
    """Son örneklerdeki artışlar ölçüm ve alarm kurallarını gerçek akıştan geçirir."""
    fcs = 0
    if scenario == "critical":
        fcs = [120, 120, 123, 148, 187, 326][max(0, i - SAMPLES + 6)]
    elif scenario == "warning":
        fcs = max(0, i - 18) * 18
    elif scenario == "recovery":
        fcs = 155 if i >= 20 else 0
    elif scenario == "reset":
        fcs = 2 if i < 23 else 0
    align = 14 if scenario == "alignment" and i == 23 else 0
    data = dict(fcs=fcs, alignment=align, in_errors=fcs + align + (3*i if scenario == "input" else 0),
                out_errors=0, in_discards=0, out_discards=i*12 if scenario == "discard" else 0,
                rx_unicast=i*45000 if active or scenario in ("down", "flap", "moved") else 0, rx_multicast=0, rx_broadcast=0,
                speed_mbps=(100 if scenario == "speed" and i >= 22 else 1000) if active else 0,
                uptime=50000+i*90000)
    if scenario == "partial":
        del data["fcs"]
    return data


def snapshot(code, ports, i, stamp):
    linked = [p for p in ports if p["device_type"] == "machine" and p["mac"]]
    free = [p["number"] for p in ports if not p["device_type"] and p["suitability"] == "suitable"]
    scenario = SCENARIOS.get(code)
    affected = linked[0] if linked else None
    alternate = 9 if code == "SW-HAT2-01" and 9 in free[:-1] else (free[0] if len(free) > 1 else None)
    observations, endpoints = [], []
    for p in ports:
        n = p["number"]
        condition = scenario if p is affected else None
        if p["asset_code"] == "CNC-014" and code == "SW-HAT2-01":
            condition = "critical"
        uplink = p["device_type"] == "switch" or (code != "SW-CORE-01" and bool(free) and n == free[-1])
        active = bool(p["device_type"] or uplink)
        if (condition == "down" and i >= 22) or (condition == "flap" and i in (15, 18, 21)):
            active = False
        if condition == "moved" and i >= 22 and len(free) > 1:
            active = False
        if active and p["mac"] and not uplink:
            endpoints.append(dict(port=n, mac=p["mac"], ip=p["ip"]))
        if n == alternate and i >= 22:
            if scenario == "moved" and affected:
                active = True
                endpoints.append(dict(port=n, mac=affected["mac"], ip=affected["ip"]))
            elif scenario == "unknown" or code == "SW-HAT2-01":
                active = True
                endpoints.append(dict(port=n, mac="02:AA:BB:CC:00:01" if scenario else "AA:BB:CC:01:02:03",
                                      lldp_name="Test-PC"))
        neighbor = (p["asset_code"] or "SW-CORE-01") if uplink else ""
        observations.append(dict(number=n, oper_status="up" if active else "down", uplink=bool(uplink),
                                 neighbor=neighbor, counters=counters(condition, i, active)))
    return RunInput(switch_asset_code=code, collected_at=stamp, source="file",
                    ports=observations, endpoints=endpoints)


def add_measurements(db, manager, *, include_base=False):
    """Yalnızca demo cihazları. Hedef tanımlı veya gerçek taraması olan switch'leri atla."""
    if not db.execute("SELECT 1 FROM settings WHERE key='demo' AND value='true'").fetchone():
        raise SystemExit("Ağ örnekleri yalnızca demo veritabanına eklenebilir.")
    if db.execute("SELECT 1 FROM settings WHERE key='network_demo_v2'").fetchone():
        return
    codes = {s[0] for s in SWITCHES}
    if include_base:
        codes.update(("SW-HAT2-01", "SW-HAT3-01"))
    stamp = now()
    db.execute("INSERT INTO settings VALUES ('network_demo_v2',?)", (stamp,))
    token = db.execute("""INSERT INTO collector_tokens(name,token_hash,created_by,created_at,revoked_at,revoked_by)
        VALUES ('Ağ demosu',?,?,?,?,?)""", (token_hash(secrets.token_urlsafe()), manager, stamp, stamp, manager)).lastrowid
    inventory = {}
    for code in sorted(codes):
        switch = db.execute("""SELECT id FROM devices d WHERE asset_code=? AND active=1 AND device_type='switch'
            AND description IN ('Temsili ders demosu kaydı','Mock envanter: yönetilebilir endüstriyel switch')
            AND NOT EXISTS (SELECT 1 FROM scan_targets t WHERE t.switch_id=d.id)
            AND NOT EXISTS (SELECT 1 FROM discovery_runs r WHERE r.switch_id=d.id AND r.source='snmp')""", (code,)).fetchone()
        if not switch:
            continue
        inventory[code] = db.execute("""SELECT p.number,p.suitability,i.mac,i.ip,d.asset_code,d.device_type
            FROM switch_ports p LEFT JOIN connections c ON p.id=c.port_id AND c.ended_at IS NULL
            LEFT JOIN network_interfaces i ON c.interface_id=i.id LEFT JOIN devices d ON d.id=i.device_id
            WHERE p.device_id=? ORDER BY p.number""", (switch["id"],)).fetchall()
    end = datetime.now(timezone.utc)
    for i in range(SAMPLES):
        collected = end - timedelta(minutes=15*(SAMPLES-1-i))
        for code, ports in inventory.items():
            ingest_run(db, token, snapshot(code, ports, i, collected))
    apply_demo_vlans(db)
    print(f"{len(inventory)} switch için {SAMPLES*len(inventory)} temsili tarama eklendi.")


def seed_network(path):
    if path.exists():
        raise SystemExit("Demo için yeni bir veritabanı yolu seçin.")
    seed_demo(path)
    seed_ot(path)
    seed_mock(path)
    with closing_connection(path) as db, transaction(db):
        manager = db.execute("SELECT id FROM users WHERE role='manager' AND active=1 ORDER BY id LIMIT 1").fetchone()[0]
        add_profile(db, manager, example_only=True)
        add_measurements(db, manager, include_base=True)
    print("Ağ demosu hazır. SW-HAT2-01 / Port 05 için hata artışı örneği eklendi.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    seed_network(parser.parse_args().db)
