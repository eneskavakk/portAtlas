# Switch gözlemlerini alan ve kayıtla karşılaştıran mutabakat motoru; yetkili kayıtları değiştirmez.
from collections import defaultdict
import ipaddress
import re
from backend.db.database import now, rows
from backend.errors import require

# Bu sayıdan fazla MAC görülen port, arkasında switch olan bir uplink kabul edilir ve tekil cihaz kontrolüne girmez.
MAX_ACCESS_MACS = 4
KINDS = ("moved", "unrecorded", "unknown_device", "link_down")
MAC_PATTERN = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")


# MAC adresini kayıtlardaki biçime çevirir: büyük harf, iki nokta ayraçlı; Cisco noktalı biçimini de kabul eder.
def normalize_mac(value):
    raw = re.sub(r"[^0-9A-Fa-f]", "", value or "").upper()
    mac = ":".join(raw[i:i + 2] for i in range(0, 12, 2)) if len(raw) == 12 else ""
    require(bool(MAC_PATTERN.fullmatch(mac)), f"Geçersiz MAC adresi: {value}", 422, "validation_error")
    return mac


# Gözlem IP'sini doğrular; boş değer ARP bilgisi olmadığı anlamına gelir.
def normalize_ip(value):
    if not value:
        return ""
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        require(False, f"Geçersiz IP adresi: {value}", 422, "validation_error")


# Collector anlık görüntüsünü doğrular, ayrı gözlem tablolarına yazar ve mutabakatı çalıştırır. Açık transaction içinde çağrılır.
def ingest_run(db, token_id, data):
    switch = db.execute("SELECT * FROM devices WHERE asset_code=?", (data.switch_asset_code,)).fetchone()
    require(switch is not None, "Switch kaydı bulunamadı. Collector yapılandırmasındaki varlık kodunu kontrol edin.", 404, "not_found")
    require(switch["device_type"] == "switch" and switch["active"], "Gözlem yalnızca kullanımdaki bir switch için kaydedilir.", 422, "validation_error")
    known_ports = {r["number"] for r in rows(db, "SELECT number FROM switch_ports WHERE device_id=?", (switch["id"],))}
    numbers = [p.number for p in data.ports]
    # Boş görüntü, okunamayan bir switch'i "her şey düzeldi" gibi gösterir; kabul edilmez.
    require(numbers or data.endpoints, "Anlık görüntüde port veya MAC gözlemi yok.", 422, "validation_error")
    require(len(numbers) == len(set(numbers)), "Aynı port birden fazla kez gönderildi.", 422, "validation_error")
    # Kayıtta olmayan port numarası, collector'ın port eşleştirmesinin yanlış olduğunu gösterir; veri sessizce kabul edilmez.
    unknown = sorted({*numbers, *(e.port for e in data.endpoints)} - known_ports)
    require(not unknown, f"Switch kaydında olmayan port numarası: {', '.join(map(str, unknown[:10]))}", 422, "validation_error")
    endpoints = {}
    for e in data.endpoints:
        endpoints[(e.port, normalize_mac(e.mac))] = (normalize_ip(e.ip), e.lldp_name.strip())
    stamp = now()
    run_id = db.execute("INSERT INTO discovery_runs(token_id,switch_id,source,collected_at,received_at,port_count,endpoint_count) VALUES (?,?,?,?,?,?,?)",
                        (token_id, switch["id"], data.source, data.collected_at.isoformat(), stamp, len(numbers), len(endpoints))).lastrowid
    db.executemany("INSERT INTO port_observations(run_id,port_number,oper_status,uplink) VALUES (?,?,?,?)",
                   [(run_id, p.number, p.oper_status, int(p.uplink)) for p in data.ports])
    db.executemany("INSERT INTO endpoint_observations(run_id,port_number,mac,ip,lldp_name) VALUES (?,?,?,?,?)",
                   [(run_id, port, mac, ip, name) for (port, mac), (ip, name) in endpoints.items()])
    db.execute("UPDATE collector_tokens SET last_used_at=? WHERE id=?", (stamp, token_id))
    return {"run_id": run_id, **reconcile(db, run_id)}


# Çalışmadaki gözlemleri kayıtlı bağlantılarla karşılaştırır; farkları açık kalem olarak açar veya günceller.
def reconcile(db, run_id):
    run = db.execute("SELECT * FROM discovery_runs WHERE id=?", (run_id,)).fetchone()
    switch_id, seen_at = run["switch_id"], run["collected_at"]
    ports = {r["port_number"]: r for r in rows(db, "SELECT * FROM port_observations WHERE run_id=?", (run_id,))}
    by_port = defaultdict(list)
    for e in rows(db, "SELECT * FROM endpoint_observations WHERE run_id=? ORDER BY port_number,mac", (run_id,)):
        by_port[e["port_number"]].append(e)
    # Uplink işaretli veya çok sayıda MAC taşıyan portlar, arkasındaki cihazlar başka switch'ten öğrenildiği için atlanır.
    access = {port: eps for port, eps in by_port.items() if not (ports.get(port) and ports[port]["uplink"]) and len(eps) <= MAX_ACCESS_MACS}
    interfaces = {}
    for i in rows(db, "SELECT i.id,i.mac FROM network_interfaces i JOIN devices d ON d.id=i.device_id WHERE i.mac<>'' AND i.active=1 AND d.active=1"):
        interfaces.setdefault(i["mac"].upper(), i)
    active = rows(db, """SELECT c.id,c.interface_id,c.port_id,p.device_id switch_id,p.number port_number,i.mac
        FROM connections c JOIN switch_ports p ON p.id=c.port_id JOIN network_interfaces i ON i.id=c.interface_id WHERE c.ended_at IS NULL""")
    by_interface = {c["interface_id"]: c for c in active}
    findings = []
    for port, eps in access.items():
        for e in eps:
            interface = interfaces.get(e["mac"])
            base = {"port_number": port, "mac": e["mac"], "ip": e["ip"], "lldp_name": e["lldp_name"]}
            if interface is None:
                findings.append({**base, "kind": "unknown_device", "interface_id": None, "connection_id": None})
                continue
            # Kayıtlı arayüzün son görülme bilgisi ayrı tabloda güncellenir; arayüz kaydının IP alanı değişmez.
            db.execute("""INSERT INTO interface_sightings(interface_id,run_id,switch_id,port_number,ip,seen_at) VALUES (?,?,?,?,?,?)
                ON CONFLICT(interface_id) DO UPDATE SET run_id=excluded.run_id,switch_id=excluded.switch_id,port_number=excluded.port_number,ip=excluded.ip,seen_at=excluded.seen_at
                WHERE excluded.seen_at>=interface_sightings.seen_at""", (interface["id"], run_id, switch_id, port, e["ip"], seen_at))
            connection = by_interface.get(interface["id"])
            if connection is None:
                findings.append({**base, "kind": "unrecorded", "interface_id": interface["id"], "connection_id": None})
            elif (connection["switch_id"], connection["port_number"]) != (switch_id, port):
                findings.append({**base, "kind": "moved", "interface_id": interface["id"], "connection_id": connection["id"]})
    # Kayıtlı aktif bağlantının portu kapalı görünüyorsa bağlantı fiziksel olarak kopmuş olabilir.
    for c in active:
        if c["switch_id"] == switch_id and ports.get(c["port_number"]) and ports[c["port_number"]]["oper_status"] == "down":
            findings.append({"kind": "link_down", "port_number": c["port_number"], "mac": (c["mac"] or "").upper(), "ip": "", "lldp_name": "",
                             "interface_id": c["interface_id"], "connection_id": c["id"]})
    opened = updated = 0
    keys = set()
    for f in findings:
        key = (f["kind"], f["port_number"], f["mac"])
        if key in keys:
            continue
        keys.add(key)
        existing = db.execute("SELECT * FROM reconciliation_items WHERE status='open' AND kind=? AND switch_id=? AND port_number=? AND mac=?",
                              (f["kind"], switch_id, f["port_number"], f["mac"])).fetchone()
        if existing:
            # Bağlam (arayüz/bağlantı) değişmediyse sürüm artırılmaz; açık karar formu gereksiz yere eskimez.
            changed = (existing["interface_id"], existing["connection_id"]) != (f["interface_id"], f["connection_id"])
            db.execute("""UPDATE reconciliation_items SET last_run_id=?,last_seen_at=?,still_present=1,ip=?,lldp_name=?,
                interface_id=?,connection_id=?,version=version+? WHERE id=?""",
                       (run_id, seen_at, f["ip"] or existing["ip"], f["lldp_name"] or existing["lldp_name"], f["interface_id"], f["connection_id"], int(changed), existing["id"]))
            updated += 1
        else:
            db.execute("""INSERT INTO reconciliation_items(kind,switch_id,port_number,mac,ip,lldp_name,interface_id,connection_id,
                first_run_id,last_run_id,first_seen_at,last_seen_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (f["kind"], switch_id, f["port_number"], f["mac"], f["ip"], f["lldp_name"], f["interface_id"], f["connection_id"], run_id, run_id, seen_at, seen_at))
            opened += 1
    # Bu taramada görülmeyen açık kalemler kapanmaz; yalnızca "artık görülmüyor" olarak işaretlenir.
    # Kalem, ancak çalışma o bilgiyi gerçekten içeriyorsa temizlenir: port durumu gelmeyen portun link_down kalemi korunur.
    cleared = 0
    for item in rows(db, "SELECT id,kind,port_number,mac FROM reconciliation_items WHERE status='open' AND switch_id=? AND still_present=1", (switch_id,)):
        observed = item["port_number"] in ports if item["kind"] == "link_down" else bool(by_port) or item["port_number"] in ports
        if observed and (item["kind"], item["port_number"], item["mac"]) not in keys:
            db.execute("UPDATE reconciliation_items SET still_present=0 WHERE id=?", (item["id"],))
            cleared += 1
    return {"opened": opened, "updated": updated, "cleared": cleared}


ITEM_SELECT = """SELECT r.*,s.asset_code switch_code,s.name switch_name,
 i.name interface_name,i.device_id,d.asset_code device_code,d.name device_name,
 cs.asset_code recorded_switch_code,cs.id recorded_switch_id,cp.number recorded_port,
 c.cable_id recorded_cable_id,k.label recorded_cable,u.name decided_by_name
 FROM reconciliation_items r JOIN devices s ON s.id=r.switch_id
 LEFT JOIN network_interfaces i ON i.id=r.interface_id LEFT JOIN devices d ON d.id=i.device_id
 LEFT JOIN connections c ON c.id=r.connection_id LEFT JOIN switch_ports cp ON cp.id=c.port_id
 LEFT JOIN devices cs ON cs.id=cp.device_id LEFT JOIN cables k ON k.id=c.cable_id
 LEFT JOIN users u ON u.id=r.decided_by"""


# Uyuşmazlık kalemlerini kayıtlı bağlantının switch/port/kablo bilgisiyle birlikte okur.
def items(db, where="1=1", args=()):
    return rows(db, ITEM_SELECT + " WHERE " + where + " ORDER BY r.status='open' DESC, r.last_seen_at DESC, r.id DESC LIMIT 300", args)


# Switch başına son çalışma, kuyruk sayıları ve kalemleri tek görünümde toplar.
def overview(db):
    switches = rows(db, """SELECT d.id,d.asset_code,d.name,r.id run_id,r.collected_at,r.received_at,r.source,r.port_count,r.endpoint_count
        FROM devices d LEFT JOIN discovery_runs r ON r.id=(SELECT MAX(id) FROM discovery_runs WHERE switch_id=d.id)
        WHERE d.device_type='switch' AND d.active=1 ORDER BY d.asset_code""")
    data = items(db)
    open_items = [i for i in data if i["status"] == "open"]
    counts = {kind: sum(i["kind"] == kind for i in open_items) for kind in KINDS}
    return {"switches": switches, "items": data,
            "counts": {"open": len(open_items), "not_present": sum(not i["still_present"] for i in open_items), **counts}}
