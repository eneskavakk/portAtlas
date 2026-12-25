# Switch gözlemlerini alan ve kayıtla karşılaştıran mutabakat motoru; yetkili kayıtları değiştirmez.
from collections import defaultdict
import json
import ipaddress
import re
from backend.db.database import now, rows
from backend.errors import require
from backend.services import port_health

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
def ingest_run(db, token_id, data, scan_target_id=None):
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
    run_id = db.execute("INSERT INTO discovery_runs(token_id,switch_id,source,collected_at,received_at,port_count,endpoint_count,scan_target_id) VALUES (?,?,?,?,?,?,?,?)",
                        (token_id, switch["id"], data.source, data.collected_at.isoformat(), stamp, len(numbers), len(endpoints), scan_target_id)).lastrowid
    port_health.record(db, run_id, switch["id"], token_id, data)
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
    # Taşınan cihazın eski portu doğal olarak kapalıdır; aynı değişiklik için ikinci kalem açılmaz.
    moved = {f["connection_id"] for f in findings if f["kind"] == "moved"}
    moved |= {r[0] for r in db.execute("SELECT connection_id FROM reconciliation_items WHERE status='open' AND kind='moved'")}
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
        elif f["kind"] != "link_down" or f["connection_id"] not in moved:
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


RUN_SELECT = """SELECT r.id,r.switch_id,d.asset_code switch_code,d.name switch_name,d.model switch_model,
    r.source,r.collected_at,r.received_at,r.port_count,r.endpoint_count
    FROM discovery_runs r JOIN devices d ON d.id=r.switch_id"""
RUN_PAGE_SIZE = 10


# Listeyi en yeni çalışma kimliğinde sabitler, otomatik taramalar sayfaları kaydırmaz.
def run_history(db, page=1, anchor=None, switch_id=None):
    if anchor is None:
        anchor = db.execute("SELECT coalesce(max(id),0) FROM discovery_runs").fetchone()[0]
    where = " WHERE r.id<=?"
    args = [anchor]
    if switch_id is not None:
        where += " AND r.switch_id=?"
        args.append(switch_id)
    total = db.execute("SELECT count(*) FROM discovery_runs r" + where, args).fetchone()[0]
    pages = max(1, (total + RUN_PAGE_SIZE - 1) // RUN_PAGE_SIZE)
    page = min(page, pages)
    runs = rows(db, RUN_SELECT + where + " ORDER BY r.id DESC LIMIT ? OFFSET ?",
                (*args, RUN_PAGE_SIZE, (page - 1) * RUN_PAGE_SIZE))
    switches = rows(db, """SELECT d.id,d.asset_code FROM devices d WHERE EXISTS
        (SELECT 1 FROM discovery_runs r WHERE r.switch_id=d.id) ORDER BY d.asset_code""")
    return {"runs": runs, "switches": switches, "total": total, "page": page, "pages": pages, "anchor": anchor}


# Yalnızca seçilen taramanın gözlemlerini okur, bugünkü envanter eşleşmelerini ayrı tutar.
def run_detail(db, run_id):
    run = db.execute(RUN_SELECT + " WHERE r.id=?", (run_id,)).fetchone()
    require(run is not None, "Tarama sonucu bulunamadı.", 404, "not_found")
    ports = {}
    for row in rows(db, "SELECT * FROM port_observations WHERE run_id=?", (run_id,)):
        ports[row["port_number"]] = {"port_number": row["port_number"], "oper_status": row["oper_status"],
            "uplink": bool(row["uplink"]), "endpoints": [], "health": port_health.unpack(row),
            "vlan": json.loads(row["vlan_json"]) if row["vlan_json"] else None}
    devices = defaultdict(list)
    for row in rows(db, """SELECT DISTINCT i.mac,d.id,d.asset_code,d.name FROM network_interfaces i
            JOIN devices d ON d.id=i.device_id WHERE i.active=1 AND d.active=1
            AND i.mac IN (SELECT mac FROM endpoint_observations WHERE run_id=?) ORDER BY d.asset_code""", (run_id,)):
        devices[row.pop("mac")].append(row)
    for endpoint in rows(db, """SELECT port_number,mac,ip,lldp_name FROM endpoint_observations
            WHERE run_id=? ORDER BY port_number,mac""", (run_id,)):
        number = endpoint.pop("port_number")
        # Kısmi collector görüntüsünde MAC bulunabilir, port durumu ve uplink bilgisi hiç gelmemiş olabilir.
        port = ports.setdefault(number, {"port_number": number, "oper_status": None, "uplink": None, "endpoints": []})
        endpoint["current_devices"] = devices.get(endpoint["mac"], [])
        port["endpoints"].append(endpoint)
    return {**run, "ports": [ports[key] for key in sorted(ports)]}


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
