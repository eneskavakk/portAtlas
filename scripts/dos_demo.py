"""Demo switch'lerinin eski ölçümlerine temsili trafik ve DoS alarmları ekler. Hiçbir cihaza istek göndermez."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import random

from backend.db.database import closing_connection, initialize, now, transaction
from backend.services import dos, port_health

# Switch, kaçıncı makine portu, taraf, etkilenen son örnekler (0 = en yeni), paket/sn, paket boyu.
ATTACKS = [
    ("SW-HAT1-01", 1, "rx", (0, 1), 38_000, 70, "unicast"),       # Flood gönderen cihaz, sürüyor
    ("SW-HAT1-01", 2, "tx", (0, 1), 36_500, 70, "unicast"),       # Aynı flood'un hedefi, sürüyor
    ("SW-MON2-01", 1, "rx", (3,), 4_200, 64, "broadcast"),        # Broadcast fırtınası, bitmiş
    ("SW-LOJ-01", 1, "rx", (0, 1, 2), 9_000, 1100, "unicast"),    # Olağandışı artış, sürüyor
    ("SW-HAT4-01", 1, "tx", (6, 7, 8), 74_000, 1420, "unicast"),  # Yedekleme, karar verilmiş
    ("SW-HAT5-02", 1, "rx", (5,), 11_000, 90, "unicast"),         # Yük testi, karar verilmiş
]
DECISIONS = {
    "SW-HAT4-01": ("expected", "Temsili kayıt: planlı gece yedeklemesi."),
    "SW-HAT5-02": ("false_alarm", "Temsili kayıt: bakım ekibinin ağ testi."),
}


def demo_runs(db):
    """Yalnızca demo toplayıcısının dosya taramaları. Gerçek SNMP taraması veya hedefi olan switch atlanır."""
    return db.execute("""SELECT r.id,r.switch_id,s.asset_code,r.collected_at FROM discovery_runs r
        JOIN devices s ON s.id=r.switch_id JOIN collector_tokens k ON k.id=r.token_id
        WHERE k.name='Ağ demosu' AND k.revoked_at IS NOT NULL AND r.source='file' AND s.active=1
        AND s.description IN ('Temsili ders demosu kaydı','Mock envanter: yönetilebilir endüstriyel switch')
        AND NOT EXISTS (SELECT 1 FROM scan_targets t WHERE t.switch_id=s.id)
        AND NOT EXISTS (SELECT 1 FROM discovery_runs x WHERE x.switch_id=s.id AND x.source='snmp')
        ORDER BY s.id,julianday(r.collected_at),r.id""").fetchall()


def add_traffic(db):
    if not db.execute("SELECT 1 FROM settings WHERE key='demo' AND value='true'").fetchone():
        raise SystemExit("DoS örnekleri yalnızca demo veritabanına eklenebilir.")
    if db.execute("SELECT 1 FROM settings WHERE key='dos_demo_v1'").fetchone():
        raise SystemExit("DoS örnekleri bu veritabanında zaten var.")
    switches = {}
    for run in demo_runs(db):
        switches.setdefault((run["switch_id"], run["asset_code"]), []).append(run)
    if not switches:
        raise SystemExit("Demo ölçümü bulunamadı. Önce ağ demosunu yükleyin.")
    db.execute("INSERT INTO settings VALUES ('dos_demo_v1',?)", (now(),))
    noise = random.Random(7)
    for (_, code), runs in switches.items():
        latest = db.execute("""SELECT o.port_id FROM port_observations o JOIN connections c ON c.id=o.connection_id
            JOIN network_interfaces i ON i.id=c.interface_id JOIN devices d ON d.id=i.device_id
            WHERE o.run_id=? AND d.device_type='machine' AND o.uplink=0 AND o.oper_status='up'
            AND json_extract(o.health_json,'$.state')='stable' ORDER BY o.port_number""", (runs[-1]["id"],)).fetchall()
        plan = {latest[a[1]-1][0]: a for a in ATTACKS if a[0] == code and len(latest) >= a[1]}
        extra, previous = {}, {}
        for index, run in enumerate(runs):
            age = len(runs) - 1 - index
            storm = next((a for a in plan.values() if a[6] == "broadcast" and age in a[3]), None)
            for row in db.execute("SELECT * FROM port_observations WHERE run_id=? AND port_id IS NOT NULL ORDER BY port_number", (run["id"],)).fetchall():
                port, counters = row["port_id"], json.loads(row["counters_json"] or "{}")
                if not counters:
                    continue
                prior = previous.get(port)
                seconds = row["sampled_at"] - prior["sampled_at"] if prior else 0
                more = extra.setdefault(port, dict.fromkeys(("rx_unicast", "rx_broadcast", "rx_octets", "tx_unicast", "tx_broadcast", "tx_octets"), 0))
                if seconds > 0 and row["oper_status"] == "up":
                    received = max(0, counters.get("rx_unicast", 0) - prior["raw_rx"])
                    sent = int(noise.uniform(25, 70) * seconds)
                    more["rx_octets"] += int(received * noise.uniform(250, 600))
                    more["tx_unicast"] += sent
                    more["tx_octets"] += int(sent * noise.uniform(250, 600))
                    attack = plan.get(port)
                    if attack and age in attack[3]:
                        _, _, side, _, pps, size, kind = attack
                        packets = int(pps * noise.uniform(.93, 1.07) * seconds)
                        more[f"{side}_{kind}"] += packets
                        more[f"{side}_octets"] += packets * size
                    elif storm:
                        # Switch broadcast'i diğer portlara çoğaltır.
                        more["tx_broadcast"] += int(storm[4] * seconds)
                        more["tx_octets"] += int(storm[4] * seconds) * storm[5]
                raw_rx = counters.get("rx_unicast", 0)
                counters.update({k: counters.get(k, 0) + v for k, v in more.items()}, tx_multicast=0)
                same = bool(prior and prior["connection_id"] == row["connection_id"] and prior["uplink"] == row["uplink"])
                traffic = dos.measure(db, port, row["connection_id"], counters, prior if same else None, seconds if same else 0)
                # Eklenen paketler kablo sağlığının alınan paket toplamına da yansır; sağlık durumu değişmemelidir.
                health = json.loads(row["health_json"])
                if "received" in health and prior:
                    fresh = port_health.evaluate(counters, json.loads(prior["counters_json"]), seconds)
                    if fresh["state"] != health["state"]:
                        raise SystemExit("Demo ölçümü beklenen biçimde değil; değişiklik yapılmadı.")
                    health = fresh
                db.execute("UPDATE port_observations SET counters_json=?,traffic_json=?,health_json=? WHERE id=?",
                           (json.dumps(counters), json.dumps(traffic), json.dumps(health), row["id"]))
                dos.sync_alert(db, port, row["connection_id"], row["id"], traffic,
                               datetime.fromtimestamp(row["sampled_at"], timezone.utc).isoformat())
                previous[port] = {"sampled_at": row["sampled_at"], "connection_id": row["connection_id"], "uplink": row["uplink"],
                                  "raw_rx": raw_rx, "counters_json": json.dumps(counters), "traffic_json": json.dumps(traffic)}
    manager = db.execute("SELECT id FROM users WHERE role='manager' AND active=1 ORDER BY id LIMIT 1").fetchone()[0]
    for code, (decision, reason) in DECISIONS.items():
        for alert in db.execute("""SELECT a.id,a.version FROM dos_alerts a JOIN switch_ports p ON p.id=a.port_id
                JOIN devices s ON s.id=p.device_id WHERE s.asset_code=? AND a.status='open'""", (code,)).fetchall():
            dos.decide(db, alert["id"], decision, reason, alert["version"], manager)
    total = db.execute("SELECT COUNT(*),SUM(status='open') FROM dos_alerts").fetchone()
    print(f"{len(switches)} demo switch'e temsili trafik eklendi. Alarm: {total[0]} ({total[1] or 0} açık).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    path = parser.parse_args().db
    if not path.exists():
        raise SystemExit("Veritabanı bulunamadı.")
    initialize(path)
    with closing_connection(path) as connection, transaction(connection):
        add_traffic(connection)
