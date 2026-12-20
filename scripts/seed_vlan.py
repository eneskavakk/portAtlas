"""Temsili fabrika taramalarına VLAN üyeliklerini ve uyumlu örnek IP bloklarını ekle."""
import argparse
import os
from pathlib import Path

from backend.db.database import ROOT, closing_connection, initialize, transaction
from backend.discovery_schemas import PortVlan

NAMES = {10: "Üretim", 20: "Bakım", 30: "Otomasyon", 40: "Kalite", 50: "Lojistik", 60: "Görüntü işleme"}
CORE = "SW-CORE-01"
# Varsayılan fabrika demosundaki erişim portları. Montajda 01 -> 10 taşıması
# ve lojistikte 08 numaralı test portu da örnek taramalarda yer alır.
ACCESS = {
    "SW-BOYA-01": {10: [2, 3], 20: [5, 6]},
    "SW-HAT1-01": {10: [1, 3, 5, 6, 7, 9, 10], 20: [2, 11, 12]},
    "SW-HAT1-02": {20: [1], 30: [3]},
    "SW-HAT2-02": {10: [3, 4], 20: [1]},
    "SW-HAT4-01": {10: [1], 30: [2, 3]},
    "SW-HAT5-01": {10: [2, 3], 30: [1, 4, 5]},
    "SW-HAT5-02": {20: [3], 30: [1, 2]},
    "SW-MON1-01": {10: [1, 3, 5, 10], 20: [2, 6, 8], 30: [7, 9], 40: [4]},
    "SW-MON2-01": {20: [4], 40: [1, 3, 5, 6]},
    "SW-LOJ-01": {20: [3, 8], 50: [1, 2, 4, 5, 6]},
    "SW-KK-01": {40: [2, 3], 60: [1]},
}


def membership(ids, trunk=False):
    return PortVlan(mode="trunk" if trunk else "access", members=[
        dict(id=vid, name=NAMES[vid], tagged=trunk) for vid in ids
    ]).model_dump_json()


def sync_demo_ips(db, runs, access):
    """Yalnızca üretilmiş taramayla hâlâ eşleşen mock arayüzleri güncelle."""
    params = ",".join("?" for _ in runs)
    endpoints = db.execute(f"""SELECT DISTINCT e.port_number, e.mac, e.ip, i.id
        FROM endpoint_observations e JOIN network_interfaces i ON i.mac=e.mac AND i.ip=e.ip
        JOIN devices d ON d.id=i.device_id
        WHERE e.run_id IN ({params}) AND d.description='Mock envanter kaydı'
        AND d.device_type='machine' AND i.active=1 AND e.mac LIKE '00:1B:44:%'
        AND e.ip LIKE '192.168.20.%'
        AND NOT EXISTS (SELECT 1 FROM interface_sightings s WHERE s.interface_id=i.id
                        AND s.run_id NOT IN ({params}))""", runs + runs).fetchall()
    for port, mac, old, interface in endpoints:
        vid = access.get(port)
        if not vid or vid == 20:
            continue
        ip = f"192.168.{vid}.{old.split('.')[-1]}"
        if db.execute("SELECT 1 FROM network_interfaces WHERE ip=? AND id<>?", (ip, interface)).fetchone():
            raise SystemExit(f"Örnek IP kullanımda ({ip}). İşlem geri alındı.")
        db.execute("UPDATE network_interfaces SET ip=? WHERE id=? AND ip=?", (ip, interface, old))
        db.execute(f"""UPDATE endpoint_observations SET ip=? WHERE mac=? AND ip=?
            AND run_id IN ({params})""", [ip, mac, old, *runs])
        db.execute(f"""UPDATE interface_sightings SET ip=? WHERE interface_id=? AND ip=?
            AND run_id IN ({params})""", [ip, interface, old, *runs])
        db.execute(f"""UPDATE reconciliation_items SET ip=? WHERE interface_id=? AND ip=?
            AND first_run_id IN ({params}) AND last_run_id IN ({params}) AND status='open'""",
            [ip, interface, old, *runs, *runs])


def apply_demo_vlans(db):
    if not db.execute("SELECT 1 FROM settings WHERE key='demo' AND value='true'").fetchone():
        raise SystemExit("Bu komut yalnızca demo veritabanında çalışır.")
    changed = 0
    for code in [*ACCESS, CORE]:
        runs = [r[0] for r in db.execute("""SELECT r.id FROM discovery_runs r
            JOIN devices d ON d.id=r.switch_id JOIN collector_tokens t ON t.id=r.token_id
            WHERE d.asset_code=? AND d.description='Mock envanter: yönetilebilir endüstriyel switch'
            AND r.source='file' AND t.name='Ağ demosu' AND t.revoked_at IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM scan_targets WHERE switch_id=d.id)
            AND NOT EXISTS (SELECT 1 FROM discovery_runs WHERE switch_id=d.id AND source='snmp')""", (code,))]
        if not runs:
            continue
        access = {port: vid for vid, ports in ACCESS.get(code, {}).items() for port in ports}
        params = ",".join("?" for _ in runs)
        ports = db.execute(f"""SELECT id, run_id, port_number, uplink, neighbor, vlan_json
            FROM port_observations WHERE run_id IN ({params})""", runs).fetchall()
        updates = []
        for row in ports:
            number = row["port_number"]
            if row["uplink"]:
                peer = row["neighbor"] if code == CORE else code
                if peer not in ACCESS or (code != CORE and row["neighbor"] != CORE):
                    continue
                value = membership(ACCESS[peer], trunk=True)
            elif number in access:
                value = membership([access[number]])
            else:
                continue
            if row["vlan_json"] is not None:
                if row["vlan_json"] != value:
                    break
            else:
                updates.append((value, row["id"], row["run_id"]))
        else:
            # Var olan özel VLAN ayarlarına dokunma. Eski boyahane örneğinde
            # üyelikler tam olsa bile IP bloklarını bir kez eşleştir.
            db.executemany("UPDATE port_observations SET vlan_json=? WHERE id=? AND vlan_json IS NULL",
                           [(value, oid) for value, oid, _ in updates])
            changed += len({run for _, _, run in updates})
            if access:
                sync_demo_ips(db, runs, access)
    return changed


def seed_vlan(path):
    if not path.is_file():
        raise SystemExit("Önce ağ demosunu hazırlayın.")
    with closing_connection(path) as db:
        if not db.execute("SELECT 1 FROM settings WHERE key='demo' AND value='true'").fetchone():
            raise SystemExit("Bu komut yalnızca demo veritabanında çalışır.")
    initialize(path)
    with closing_connection(path) as db, transaction(db):
        return apply_demo_vlans(db)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path(os.getenv("PORTATLAS_DB", ROOT / "data/portatlas.db")))
    result = seed_vlan(parser.parse_args().db)
    print(f"{result} temsili taramaya VLAN üyeliği eklendi.")
