"""Salt okunur sayaçların farkları ve fiziksel bağlantı bağlamındaki arıza kayıtları."""
from datetime import datetime
import json

from backend.db.database import audit, now, rows
from backend.errors import require
from backend.services import dos

ERRORS = ("fcs", "alignment", "in_errors", "out_errors", "in_discards", "out_discards")
RX = ("rx_unicast", "rx_multicast", "rx_broadcast")
ALERTS = ("warning", "critical")
# Pilot için başlangıç eşikleri. Ölçüm aralığı 15 dakikaya ölçeklenir.
WARNING, CRITICAL = 10, 100


def evaluate(current, previous, elapsed):
    """İki örneği aynı port ve bağlantı içinde karşılaştır. Eksik sayaç sıfır değildir."""
    if not any(k in current for k in ERRORS):
        return {"state": "missing"}
    if not previous or elapsed <= 0:
        return {"state": "baseline"}
    keys = [k for k in ERRORS + RX if k in current and k in previous]
    if (any(current.get(k) != previous.get(k) for k in ("if_index", "discontinuity"))
            or current.get("uptime", 0) < previous.get("uptime", 0)
            or any(current[k] < previous[k] for k in keys)):
        return {"state": "reset"}
    delta = {k: current[k] - previous[k] for k in keys}
    if not any(k in delta for k in ERRORS):
        return {"state": "baseline"}
    # FCS ve hizalama hataları genel giriş hatalarına dahil olabilir, iki kez sayma.
    physical = delta.get("fcs", 0) + delta.get("alignment", 0)
    rate = physical * 900 / elapsed
    if physical >= 3 and rate >= WARNING:
        state = "critical" if rate >= CRITICAL and physical >= 10 else "warning"
    elif physical or delta.get("in_errors") or delta.get("out_errors"):
        state = "watch"
    elif delta.get("in_discards") or delta.get("out_discards"):
        state = "discard"
    else:
        state = "stable" if "fcs" in delta else "partial"
    result = {"state": state, "seconds": round(elapsed, 3),
              "delta": {k: delta[k] for k in ERRORS if k in delta}}
    if all(k in delta for k in RX):
        received = sum(delta[k] for k in RX)
        result["received"] = received
        if "fcs" in delta and received + delta["fcs"]:
            result["fcs_ppm"] = round(delta["fcs"] * 1e6 / (received + delta["fcs"]), 2)
    return result


def record(db, run_id, switch_id, token_id, data):
    ports = {r["number"]: r for r in db.execute("""
        SELECT p.number,p.id,c.id connection_id,c.started_at FROM switch_ports p
        LEFT JOIN connections c ON c.port_id=p.id AND c.ended_at IS NULL WHERE p.device_id=?""", (switch_id,))}
    stamp = data.collected_at.timestamp()
    for port in data.ports:
        entry = ports[port.number]
        connection = entry["connection_id"]
        if connection and stamp < datetime.fromisoformat(entry["started_at"]).timestamp():
            connection = None
        counters = port.counters.model_dump(exclude_none=True) if port.counters else {}
        prior = db.execute("""SELECT o.*,r.source,r.token_id FROM port_observations o
            JOIN discovery_runs r ON r.id=o.run_id WHERE o.port_id=?
            ORDER BY o.sampled_at DESC,o.id DESC LIMIT 1""", (entry["id"],)).fetchone()
        comparable = (prior and prior["connection_id"] == connection and prior["source"] == data.source
                      and prior["token_id"] == token_id and prior["uplink"] == port.uplink)
        health = evaluate(counters, json.loads(prior["counters_json"]) if comparable else None,
                          stamp - prior["sampled_at"] if comparable else 0)
        traffic = dos.measure(db, entry["id"], connection, counters, prior if comparable else None,
                              stamp - prior["sampled_at"] if comparable else 0)
        observation = db.execute("""INSERT INTO port_observations(run_id,port_number,oper_status,uplink,port_id,
            connection_id,sampled_at,counters_json,health_json,neighbor,vlan_json,traffic_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (run_id, port.number, port.oper_status, int(port.uplink), entry["id"], connection,
                    stamp, json.dumps(counters), json.dumps(health), port.neighbor,
                    port.vlan.model_dump_json() if port.vlan else None, json.dumps(traffic))).lastrowid
        dos.sync_alert(db, entry["id"], connection, observation, traffic, data.collected_at.isoformat())


def unpack(row):
    health = json.loads(row["health_json"] or '{"state":"missing"}')
    return {**health, "observation_id": row["id"], "counters": json.loads(row["counters_json"] or "{}")}


def history(db, port_id):
    return [{**unpack(r), "collected_at": r["collected_at"], "source": r["source"],
             "oper_status": r["oper_status"], "connection_id": r["connection_id"], "cable_label": r["label"]}
            for r in db.execute("""SELECT o.*,r.collected_at,r.source,k.label FROM port_observations o
                JOIN discovery_runs r ON r.id=o.run_id LEFT JOIN connections c ON c.id=o.connection_id
                LEFT JOIN cables k ON k.id=c.cable_id WHERE o.port_id=?
                ORDER BY o.sampled_at DESC,o.id DESC LIMIT 48""", (port_id,))]


LATEST = """SELECT r.id FROM discovery_runs r WHERE r.switch_id=s.id
            ORDER BY julianday(r.collected_at) DESC,r.id DESC LIMIT 1"""


def network(db, switch_id=None):
    """Her switch için tek görüntü. Kayıt ve gözlem aynı olmayan iki ayrı veri kaynağıdır."""
    switches = rows(db, f"""SELECT s.id,s.asset_code,s.name,l.name location,r.id run_id,r.collected_at,
        r.source,t.last_status FROM devices s JOIN locations l ON l.id=s.location_id
        LEFT JOIN discovery_runs r ON r.id=({LATEST})
        LEFT JOIN scan_targets t ON t.switch_id=s.id
        WHERE s.device_type='switch' AND s.active=1 AND (? IS NULL OR s.id=?) ORDER BY s.asset_code""",
        (switch_id, switch_id))
    # Kimliği yalnızca tek bir etkin arayüzle eşleşen MAC için göster.
    known = {r["mac"]: r for r in rows(db, """SELECT upper(i.mac) mac,
        CASE WHEN COUNT(*)=1 THEN MIN(d.asset_code) END asset_code,
        CASE WHEN COUNT(*)=1 THEN MIN(d.id) END device_id,
        CASE WHEN COUNT(*)=1 THEN MIN(c.port_id) END port_id
        FROM network_interfaces i JOIN devices d ON d.id=i.device_id
        LEFT JOIN connections c ON c.interface_id=i.id AND c.ended_at IS NULL
        WHERE i.active=1 AND d.active=1 AND i.mac<>'' GROUP BY upper(i.mac)""")}
    active = {(r["port_id"], r["connection_id"]): r["incident_id"] for r in db.execute("""
        SELECT o.port_id,o.connection_id,h.incident_id FROM health_incidents h
        JOIN incidents n ON n.id=h.incident_id JOIN port_observations o ON o.id=h.observation_id
        WHERE n.status NOT IN ('resolved','cancelled') ORDER BY h.incident_id""")}
    for switch in switches:
        run = switch["run_id"]
        ports = rows(db, """SELECT p.id,p.number,p.suitability,c.id connection_id,c.cable_id,k.label cable_label,
            i.name interface_name,i.mac,i.ip,d.id device_id,d.device_type,d.asset_code,d.name device_name,l.name location,
            z.code zone,z.id zone_id,ds.criticality,
            (SELECT COUNT(*) FROM incidents n WHERE n.device_id=d.id AND n.status NOT IN ('resolved','cancelled')) incidents
            FROM switch_ports p LEFT JOIN connections c ON c.port_id=p.id AND c.ended_at IS NULL
            LEFT JOIN cables k ON k.id=c.cable_id LEFT JOIN network_interfaces i ON i.id=c.interface_id
            LEFT JOIN devices d ON d.id=i.device_id LEFT JOIN locations l ON l.id=d.location_id
            LEFT JOIN zone_members m ON m.device_id=d.id LEFT JOIN security_zones z ON z.id=m.zone_id
            LEFT JOIN device_security ds ON ds.device_id=d.id WHERE p.device_id=? ORDER BY p.number""",(switch["id"],))
        observations = {r["port_number"]: r for r in db.execute(
            "SELECT * FROM port_observations WHERE run_id=?", (run,))}
        endpoints = {}
        for e in rows(db, """SELECT port_number,mac,ip,lldp_name FROM endpoint_observations
                            WHERE run_id=? ORDER BY port_number,mac""", (run,)):
            match = known.get(e["mac"])
            e["match"] = "unknown" if not match else "ambiguous" if not match["device_id"] else "known"
            if e["match"] == "known":
                e.update(asset_code=match["asset_code"], device_id=match["device_id"], registered_port=match["port_id"])
            endpoints.setdefault(e["port_number"], []).append(e)
        for p in ports:
            o = observations.get(p["number"])
            p["vlan"] = json.loads(o["vlan_json"]) if o and o["vlan_json"] else None
            p.update(oper_status=o["oper_status"] if o else None, uplink=bool(o and o["uplink"]),
                     neighbor=o["neighbor"] if o else None, endpoints=endpoints.get(p["number"], []))
            p["health"] = unpack(o) if o else {"state": "missing", "counters": {}}
            if o and o["port_id"] and o["connection_id"] != p["connection_id"]:
                p["health"] = {"state": "changed", "counters": {}}
            p["incident_id"] = active.get((p["id"], p["connection_id"]))
        switch["ports"] = ports
    return switches


def active_incident(db, port_id, connection_id):
    row = db.execute("""SELECT n.id FROM health_incidents h JOIN incidents n ON n.id=h.incident_id
        JOIN port_observations o ON o.id=h.observation_id WHERE o.port_id=? AND o.connection_id IS ?
        AND n.status NOT IN ('resolved','cancelled') ORDER BY n.id DESC LIMIT 1""", (port_id, connection_id)).fetchone()
    return row[0] if row else None


def create_incident(db, observation_id, actor_id):
    existing = db.execute("SELECT incident_id FROM health_incidents WHERE observation_id=?", (observation_id,)).fetchone()
    if existing:
        return {"id": existing[0]}
    row = db.execute(f"""SELECT o.*,p.device_id switch_id,s.asset_code,r.collected_at,r.source,
        c.id active_id,i.device_id,k.label FROM port_observations o
        JOIN switch_ports p ON p.id=o.port_id JOIN devices s ON s.id=p.device_id
        JOIN discovery_runs r ON r.id=o.run_id
        LEFT JOIN connections c ON c.port_id=p.id AND c.ended_at IS NULL
        LEFT JOIN network_interfaces i ON i.id=c.interface_id LEFT JOIN cables k ON k.id=c.cable_id
        WHERE o.id=? AND s.active=1 AND o.run_id=({LATEST})""", (observation_id,)).fetchone()
    require(row and row["active_id"] == row["connection_id"], "Ölçüm veya bağlantı değişti. Ekranı yenileyin.")
    health = unpack(row)
    require(health["state"] in ALERTS, "Bu ölçümde fiziksel bağlantı uyarısı yok.", 422)
    previous = active_incident(db, row["port_id"], row["connection_id"])
    if previous:
        return {"id": previous}
    label = f"{row['asset_code']} / Port {row['port_number']}"
    if row["label"]:
        label += " · " + row["label"]
    delta = health["delta"]
    fcs = f"+{delta['fcs']}" if "fcs" in delta else "—"
    alignment = f"+{delta['alignment']}" if "alignment" in delta else "—"
    note = (f"{label} · {row['collected_at']} · {row['source']} #{row['run_id']}\n"
            f"{health['seconds']} sn içinde FCS {fcs}, hizalama {alignment}. "
            "Kablo, konnektör, port ve cihaz arayüzünü sahada kontrol edin.")
    incident = db.execute("""INSERT INTO incidents(device_id,title,description,priority,created_by,created_at)
            VALUES (?,?,?,?,?,?)""", (row["device_id"] or row["switch_id"], "Fiziksel bağlantı şüphesi · " + label,
            note, "high" if health["state"] == "critical" else "medium", actor_id, now())).lastrowid
    db.execute("INSERT INTO health_incidents VALUES (?,?)", (observation_id, incident))
    audit(db, "incident", incident, "create", None, {"observation_id": observation_id,
          "port_id": row["port_id"], "connection_id": row["connection_id"]}, note, actor_id)
    return {"id": incident}
