"""Port sayaçlarından DoS belirtisi arar. Paket içeriği görülmez: sonuç kanıt değil, saha kontrolü için uyarıdır."""
from datetime import datetime, timezone
import json
from statistics import median

from backend.db.database import audit, now, rows
from backend.errors import require

# Pilot başlangıç eşikleri; saha trafiğine göre ayarlanmalıdır.
MIN_SECONDS = 10          # Switch SNMP sayaçlarını birkaç saniyede bir yeniler; daha kısa aralık yanıltır.
HISTORY, MIN_HISTORY = 20, 5
FACTOR = 5                # Port kendi normalinin bu katını aşarsa artış sayılır.
SURGE_PPS = 1000
FLOOD_PPS, FLOOD_BYTES = 5000, 200   # Çok sayıda küçük paket, SYN/UDP/ICMP flood'un tipik izidir.
BROADCAST_PPS = 1000
SATURATION = 0.8
ACCEPTED_MARGIN = 1.5     # "Beklenen trafik" kararındaki tepe değerin üstünde bırakılan pay.
SIDES = {"rx": "source", "tx": "target"}   # Switch'e giren trafik kaynağı, çıkan trafik hedefi işaret eder.
RAISED = ("watch", "alert")


# İki sayaç örneğinden saniyelik hız üretir; sayaç sıfırlandıysa veya arayüz değiştiyse None döner.
def rates(current, previous, seconds):
    if (any(current.get(k) != previous.get(k) for k in ("if_index", "discontinuity"))
            or current.get("uptime", 0) < previous.get("uptime", 0)):
        return None
    result = {}
    for side in SIDES:
        names = {"packets": [f"{side}_unicast", f"{side}_multicast", f"{side}_broadcast"], "octets": [f"{side}_octets"]}
        delta = {}
        for group, keys in names.items():
            if all(k in current and k in previous for k in keys):
                if any(current[k] < previous[k] for k in keys):
                    return None
                delta[group] = [current[k] - previous[k] for k in keys]
        if "packets" in delta:
            result[f"{side}_pps"] = round(sum(delta["packets"]) / seconds, 1)
            result[f"{side}_broadcast"] = round(delta["packets"][2] / seconds, 1)
        if "octets" in delta:
            result[f"{side}_mbps"] = round(delta["octets"][0] * 8 / 1e6 / seconds, 3)
    return result


# Hızları sabit alt sınır ve portun kendi normaliyle karşılaştırır. accepted: sorumlunun beklenen saydığı tepe değerler.
def find_signals(rate, normal, accepted, speed):
    found = []

    def add(kind, side, metric, value, limit, severity):
        if value > accepted.get(metric, 0) * ACCEPTED_MARGIN:
            found.append({"kind": kind, "role": SIDES[side], "metric": metric, "value": value, "limit": round(limit, 1), "severity": severity})

    for side in SIDES:
        pps, mbps, broadcast = (rate.get(f"{side}_{k}") for k in ("pps", "mbps", "broadcast"))
        usual = normal.get(f"{side}_pps")
        if pps is not None:
            # Switch broadcast'i bütün portlara çoğaltır; diğer portlar hedef sanılmasın diye çıkış tarafında sayılmaz.
            directed = pps if side == "rx" else round(pps - broadcast, 1)
            flood_limit = max(FLOOD_PPS, FACTOR * (usual or 0))
            if mbps is not None and directed >= flood_limit and mbps * 1e6 / 8 / pps <= FLOOD_BYTES:
                add("flood", side, f"{side}_pps", directed, flood_limit, "critical")
            storm_limit = max(BROADCAST_PPS, FACTOR * normal.get(f"{side}_broadcast", 0))
            if side == "rx" and broadcast >= storm_limit:
                add("broadcast", side, "rx_broadcast", broadcast, storm_limit, "critical")
            if usual is not None and directed >= max(SURGE_PPS, FACTOR * usual):
                add("surge", side, f"{side}_pps", directed, max(SURGE_PPS, FACTOR * usual), "warning")
        if mbps is not None and speed and mbps >= SATURATION * speed:
            add("saturation", side, f"{side}_mbps", mbps, SATURATION * speed, "warning")
    order = ("flood", "broadcast", "saturation", "surge")
    return sorted(found, key=lambda s: (order.index(s["kind"]), -s["value"] / max(s["limit"], 1)))


# Kritik belirti hemen, yalnızca artış veya doluluk ise ikinci ölçümde de sürerse alarm olur (dosya kopyalama ayıklanır).
def evaluate(current, previous, seconds, history=(), accepted=None, was_raised=False):
    if not any(f"{side}_{k}" in current for side in SIDES for k in ("unicast", "octets")):
        return {"state": "missing"}
    if not previous or seconds <= 0:
        return {"state": "baseline"}
    if seconds < MIN_SECONDS:
        return {"state": "short"}
    rate = rates(current, previous, seconds)
    if rate is None:
        return {"state": "reset"}
    if not rate:
        return {"state": "baseline"}
    normal = {}
    if len(history) >= MIN_HISTORY:
        for key in rate:
            values = [h[key] for h in history if key in h]
            if len(values) >= MIN_HISTORY:
                normal[key] = round(median(values), 3)
    signals = find_signals(rate, normal, accepted or {}, current.get("speed_mbps"))
    if signals:
        state = "alert" if was_raised or signals[0]["severity"] == "critical" else "watch"
    else:
        state = "normal" if normal else "learning"
    return {"state": state, "seconds": round(seconds, 1), "rates": rate, "normal": normal, "signals": signals}


# Portun aynı bağlantıdaki normal ölçümlerini ve kabul edilmiş seviyesini okuyup yeni ölçümü değerlendirir.
def measure(db, port_id, connection_id, counters, prior, seconds):
    history, accepted = [], {}
    if prior:
        history = [json.loads(r[0])["rates"] for r in db.execute("""SELECT traffic_json FROM port_observations
            WHERE port_id=? AND connection_id IS ? AND json_extract(traffic_json,'$.state') IN ('normal','learning')
            ORDER BY sampled_at DESC,id DESC LIMIT ?""", (port_id, connection_id, HISTORY))]
        for row in db.execute("SELECT peak_json FROM dos_alerts WHERE port_id=? AND connection_id IS ? AND decision='expected'", (port_id, connection_id)):
            accepted = merge_peak(accepted, json.loads(row[0]))
    before = json.loads(prior["traffic_json"] or "{}") if prior else {}
    return evaluate(counters, json.loads(prior["counters_json"] or "{}") if prior else None, seconds, history, accepted,
                    before.get("state") in RAISED)


def merge_peak(old, new):
    return {k: max(old.get(k, 0), new.get(k, 0)) for k in {*old, *new}}


# Ölçüm sonucunu alarm kaydına işler. Trafik normale dönünce alarm kapanmaz, "sürmüyor" olarak işaretlenir.
def sync_alert(db, port_id, connection_id, observation_id, traffic, seen_at):
    if traffic["state"] in ("normal", "learning"):
        db.execute("UPDATE dos_alerts SET active=0 WHERE port_id=? AND active=1", (port_id,))
        return
    if traffic["state"] != "alert":
        return
    top = traffic["signals"][0]
    # Kararı verilmiş ama hâlâ süren olay veya açık arızası olan saldırı, her taramada yeni alarm üretmez.
    current = db.execute("""SELECT a.* FROM dos_alerts a LEFT JOIN incidents n ON n.id=a.incident_id WHERE a.port_id=?
        AND (a.status='open' OR a.active=1 OR n.status NOT IN ('resolved','cancelled')) ORDER BY a.status='open' DESC,a.id DESC LIMIT 1""", (port_id,)).fetchone()
    if current and current["status"] == "closed" and current["decision"] != "attack" and current["severity"] == "warning" and top["severity"] == "critical":
        db.execute("UPDATE dos_alerts SET active=0 WHERE id=?", (current["id"],))
        current = None
    if current is None:
        db.execute("""INSERT INTO dos_alerts(port_id,connection_id,first_observation_id,last_observation_id,kind,role,severity,
            signals_json,peak_json,baseline_json,started_at,last_seen_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (port_id, connection_id, observation_id, observation_id, top["kind"], top["role"], top["severity"],
                    json.dumps(traffic["signals"]), json.dumps(traffic["rates"]), json.dumps(traffic["normal"]), seen_at, seen_at))
        return
    # Yalnızca ağırlaşan alarm sürüm değiştirir; açık karar formu her taramada eskimez.
    worse = current["status"] == "open" and current["severity"] == "warning" and top["severity"] == "critical"
    head = top if worse else current
    db.execute("""UPDATE dos_alerts SET last_observation_id=?,last_seen_at=?,active=1,peak_json=?,kind=?,role=?,severity=?,
        signals_json=?,version=version+? WHERE id=?""",
               (observation_id, seen_at, json.dumps(merge_peak(json.loads(current["peak_json"]), traffic["rates"])), head["kind"], head["role"], head["severity"],
                json.dumps(traffic["signals"]) if worse else current["signals_json"], int(worse), current["id"]))


ALERTS = """SELECT a.*,p.number port_number,s.id switch_id,s.asset_code switch_code,s.model switch_model,
    d.id device_id,d.asset_code device_code,d.name device_name,z.code zone,u.name decided_by_name,
    o.uplink,t.port_control,t.uplink_ports_json,s.active switch_active
    FROM dos_alerts a JOIN switch_ports p ON p.id=a.port_id JOIN devices s ON s.id=p.device_id
    JOIN port_observations o ON o.id=a.last_observation_id
    LEFT JOIN connections c ON c.id=a.connection_id LEFT JOIN network_interfaces i ON i.id=c.interface_id
    LEFT JOIN devices d ON d.id=i.device_id LEFT JOIN zone_members m ON m.device_id=d.id LEFT JOIN security_zones z ON z.id=m.zone_id
    LEFT JOIN scan_targets t ON t.switch_id=s.id LEFT JOIN users u ON u.id=a.decided_by"""


# Alarmı arayüz için açar; kapatılabilirlik yalnızca düğmeyi gösterir, yetkiyi port kontrol servisi ayrıca denetler.
def alert_view(db, row):
    data = dict(row)
    for key in ("signals", "peak", "baseline"):
        data[key] = json.loads(data.pop(key + "_json"))
    uplinks = json.loads(data.pop("uplink_ports_json") or "[]")
    data["can_disable"] = bool(data.pop("port_control") and data.pop("switch_active") and not data["uplink"] and data["port_number"] not in uplinks)
    data.pop("switch_active", None)
    data["advice"] = {r["language"]: {**json.loads(r["advice_json"]), "model": r["model"], "created_at": r["created_at"]}
                      for r in db.execute("SELECT * FROM dos_advice WHERE alert_id=?", (data["id"],))}
    # Portta son taramada görülen adresler, kayıtlı cihaz yoksa kaynağı bulmaya yardım eder.
    data["macs"] = [r[0] for r in db.execute("""SELECT e.mac FROM endpoint_observations e JOIN port_observations o ON o.run_id=e.run_id
        AND o.port_number=e.port_number WHERE o.id=? ORDER BY e.mac LIMIT 5""", (data["last_observation_id"],))]
    return data


def open_count(db):
    return db.execute("SELECT COUNT(*) FROM dos_alerts WHERE status='open'").fetchone()[0]


# Açık ve son kapanan alarmlarla her switch'in son ölçümünü tek görünümde toplar.
def overview(db):
    switches = rows(db, """SELECT s.id,s.asset_code,r.id run_id,r.collected_at,t.enabled scan_enabled,t.interval_minutes,t.last_status
        FROM devices s LEFT JOIN scan_targets t ON t.switch_id=s.id
        LEFT JOIN discovery_runs r ON r.id=(SELECT x.id FROM discovery_runs x WHERE x.switch_id=s.id ORDER BY julianday(x.collected_at) DESC,x.id DESC LIMIT 1)
        WHERE s.device_type='switch' AND s.active=1 ORDER BY s.asset_code""")
    ports = []
    for switch in switches:
        for r in rows(db, """SELECT o.port_id id,o.port_number number,o.oper_status,o.uplink,o.traffic_json,o.counters_json,
                d.asset_code device_code,d.id device_id FROM port_observations o
                LEFT JOIN connections c ON c.id=o.connection_id LEFT JOIN network_interfaces i ON i.id=c.interface_id LEFT JOIN devices d ON d.id=i.device_id
                WHERE o.run_id=? AND o.port_id IS NOT NULL ORDER BY o.port_number""", (switch["run_id"],)):
            traffic = json.loads(r.pop("traffic_json") or '{"state":"missing"}')
            speed = json.loads(r.pop("counters_json") or "{}").get("speed_mbps")
            if r["oper_status"] == "up" or traffic["state"] in RAISED:
                ports.append({**r, "switch_id": switch["id"], "speed_mbps": speed, "traffic": traffic})
    alerts = [alert_view(db, r) for r in db.execute(ALERTS + " WHERE a.status='open' ORDER BY a.active DESC,a.severity,a.id DESC").fetchall()]
    closed = [alert_view(db, r) for r in db.execute(ALERTS + " WHERE a.status='closed' ORDER BY a.decided_at DESC LIMIT 20").fetchall()]
    return {"switches": switches, "ports": ports, "alerts": alerts, "closed": closed}


# Grafik için portun son ölçümlerini eskiden yeniye verir; hız hesaplanamayan ölçüm boşluk olarak kalır.
def history(db, port_id):
    points = [{"collected_at": datetime.fromtimestamp(r["sampled_at"], timezone.utc).isoformat(), "connection_id": r["connection_id"],
               **{k: v for k, v in json.loads(r["traffic_json"]).items() if k in ("state", "rates")}}
              for r in db.execute("""SELECT sampled_at,connection_id,traffic_json FROM port_observations
                  WHERE port_id=? AND traffic_json IS NOT NULL ORDER BY sampled_at DESC,id DESC LIMIT 60""", (port_id,))]
    return points[::-1]


# Sorumlu kararını uygular: saldırı şüphesi arıza açar, beklenen trafik portun kabul edilen seviyesini yükseltir.
def decide(db, alert_id, decision, reason, version, actor_id):
    row = db.execute(ALERTS + " WHERE a.id=?", (alert_id,)).fetchone()
    require(row is not None, "Alarm bulunamadı.", 404, "not_found")
    require(row["status"] == "open", "Bu alarm için karar zaten verilmiş.")
    require(row["version"] == version, "Alarm güncellendi. Güncel bilgileri açıp tekrar deneyin.")
    incident = None
    if decision == "attack":
        label = f"{row['switch_code']} / Port {row['port_number']}"
        peak = json.loads(row["peak_json"])
        note = (f"DoS alarmı #{alert_id} · {label} · {row['started_at']}\n"
                f"Tepe değerler: gelen {peak.get('rx_pps', '—')} paket/sn, giden {peak.get('tx_pps', '—')} paket/sn. {reason}")
        incident = db.execute("INSERT INTO incidents(device_id,title,description,priority,created_by,created_at) VALUES (?,?,?,'high',?,?)",
                              (row["device_id"] or row["switch_id"], "DoS şüphesi · " + label, note, actor_id, now())).lastrowid
        audit(db, "incident", incident, "create", None, {"dos_alert_id": alert_id}, reason, actor_id)
    db.execute("""UPDATE dos_alerts SET status='closed',decision=?,decided_by=?,decided_at=?,decision_reason=?,incident_id=?,version=version+1
        WHERE id=?""", (decision, actor_id, now(), reason, incident, alert_id))
    audit(db, "dos_alert", alert_id, decision, {"status": "open"}, {"status": "closed", "incident_id": incident}, reason, actor_id)
    return {"id": alert_id, "decision": decision, "incident_id": incident}
