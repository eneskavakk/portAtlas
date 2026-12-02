# Mevcut kayıtlara dokunmadan geniş temsili envanter ekler: hatlar, switch'ler, makineler, kablolar ve bağlantılar.
"""python -m scripts.manage mock  — yalnızca yerel demo/sunum amaçlıdır."""
import random
from datetime import datetime, timedelta, timezone
from backend.db.database import initialize, closing_connection, transaction, now

MARKER = "mock_seed"

# (kod, ad, tür, üst konum kodu)
LOCATIONS = [
    ("HAT-01", "Hat 1 - Talaşlı İmalat", "line", "BLG-01"),
    ("IST-01", "İstasyon 1", "station", "HAT-01"),
    ("IST-02", "İstasyon 2", "station", "HAT-01"),
    ("HAT-04", "Hat 4 - Pres", "line", "BLG-01"),
    ("IST-10", "İstasyon 10", "station", "HAT-04"),
    ("IST-11", "İstasyon 11", "station", "HAT-04"),
    ("HAT-05", "Hat 5 - Kaynak", "line", "BLG-01"),
    ("IST-13", "İstasyon 13", "station", "HAT-05"),
    ("IST-14", "İstasyon 14", "station", "HAT-05"),
    ("BLG-02", "Montaj", "area", "TES-01"),
    ("HAT-M1", "Montaj Hattı 1", "line", "BLG-02"),
    ("IST-M1", "Montaj İstasyonu 1", "station", "HAT-M1"),
    ("IST-M2", "Montaj İstasyonu 2", "station", "HAT-M1"),
    ("HAT-M2", "Montaj Hattı 2", "line", "BLG-02"),
    ("IST-M3", "Montaj İstasyonu 3", "station", "HAT-M2"),
    ("BLG-03", "Boyahane", "area", "TES-01"),
    ("HAT-B1", "Boya Hattı", "line", "BLG-03"),
    ("IST-B1", "Boya Kabini 1", "station", "HAT-B1"),
    ("IST-B2", "Fırın", "station", "HAT-B1"),
    ("BLG-04", "Lojistik ve Depo", "area", "TES-01"),
    ("HAT-L1", "Sevkiyat", "line", "BLG-04"),
    ("IST-L1", "Rampa 1", "station", "HAT-L1"),
    ("BLG-05", "Kalite Kontrol", "area", "TES-01"),
    ("HAT-K1", "Ölçüm Odası", "line", "BLG-05"),
    ("IST-K1", "CMM Odası", "station", "HAT-K1"),
]

# (asset_code, ad, konum, marka, model, port sayısı)
SWITCHES = [
    ("SW-CORE-01", "Fabrika Çekirdek Switch'i", "BLG-01", "Cisco", "Catalyst 9300", 48),
    ("SW-HAT1-01", "Hat 1 Dağıtım Switch'i", "HAT-01", "Siemens", "SCALANCE XC216", 16),
    ("SW-HAT1-02", "Hat 1 Hücre Switch'i", "IST-02", "Hirschmann", "RS20", 8),
    ("SW-HAT2-02", "Hat 2 Hücre Switch'i", "IST-04", "Moxa", "EDS-510E", 10),
    ("SW-HAT4-01", "Hat 4 Dağıtım Switch'i", "HAT-04", "Cisco", "IE-3300", 24),
    ("SW-HAT5-01", "Hat 5 Dağıtım Switch'i", "HAT-05", "Siemens", "SCALANCE XC224", 24),
    ("SW-HAT5-02", "Kaynak Hücresi Switch'i", "IST-14", "Phoenix Contact", "FL SWITCH 2208", 8),
    ("SW-MON1-01", "Montaj 1 Dağıtım Switch'i", "HAT-M1", "Cisco", "CBS350", 24),
    ("SW-MON2-01", "Montaj 2 Dağıtım Switch'i", "HAT-M2", "Moxa", "EDS-G516E", 16),
    ("SW-BOYA-01", "Boyahane Switch'i", "HAT-B1", "Hirschmann", "MACH104", 16),
    ("SW-LOJ-01", "Lojistik Switch'i", "HAT-L1", "HPE Aruba", "2530", 24),
    ("SW-KK-01", "Kalite Kontrol Switch'i", "HAT-K1", "Cisco", "CBS250", 16),
]

# Makine şablonları: (kod öneki, ad, marka, model)
MACHINE_TYPES = {
    "talasli": [("CNC", "Dikey İşleme Merkezi", "DMG MORI", "DMU 50"), ("CNC", "CNC Torna", "Mazak", "QT-250"),
                ("CNC", "5 Eksen İşleme Merkezi", "Hermle", "C 42"), ("TAS", "Taşlama Makinesi", "Studer", "S33")],
    "pres": [("PRS", "Hidrolik Pres", "Durmazlar", "HPM 400"), ("PRS", "Eksantrik Pres", "Schuler", "MSD 250"),
             ("ABK", "Abkant Pres", "Ermaksan", "Power-Bend")],
    "kaynak": [("RBT", "Kaynak Robotu", "ABB", "IRB 1600"), ("RBT", "Punta Kaynak Robotu", "KUKA", "KR 210"),
               ("KYN", "Kaynak Güç Kaynağı", "Fronius", "TPS 500i")],
    "montaj": [("RBT", "Montaj Cobot'u", "Universal Robots", "UR10e"), ("VID", "Vidalama İstasyonu", "Atlas Copco", "PF6000"),
               ("TST", "Fonksiyon Test Standı", "National Instruments", "PXIe")],
    "boya": [("BOY", "Boya Robotu", "Dürr", "EcoRP E043"), ("FRN", "Kurutma Fırını Kontrolü", "Eurotherm", "nanodac")],
    "lojistik": [("AGV", "Otonom Taşıyıcı", "MiR", "MiR250"), ("ETK", "Etiket Yazıcı", "Zebra", "ZT411"),
                 ("TRT", "Kantar Terminali", "Mettler Toledo", "IND570")],
    "kalite": [("CMM", "Koordinat Ölçüm Makinesi", "Zeiss", "CONTURA"), ("VIS", "Görüntü İşleme Kamerası", "Cognex", "In-Sight 9000")],
    "kontrol": [("PLC", "Hat PLC'si", "Siemens", "S7-1500"), ("HMI", "Operatör Paneli", "Siemens", "TP1200 Comfort")],
}

# Switch -> (makine konumları, şablon grubu, makine adedi)
PLAN = [
    ("SW-HAT1-01", ["IST-01", "IST-02"], "talasli", 7),
    ("SW-HAT1-02", ["IST-02"], "kontrol", 2),
    ("SW-HAT2-02", ["IST-04"], "talasli", 4),
    ("SW-HAT4-01", ["IST-10", "IST-11"], "pres", 6),
    ("SW-HAT5-01", ["IST-13", "IST-14"], "kaynak", 6),
    ("SW-HAT5-02", ["IST-14"], "kontrol", 2),
    ("SW-MON1-01", ["IST-M1", "IST-M2"], "montaj", 6),
    ("SW-MON2-01", ["IST-M3"], "montaj", 4),
    ("SW-BOYA-01", ["IST-B1", "IST-B2"], "boya", 4),
    ("SW-LOJ-01", ["IST-L1"], "lojistik", 5),
    ("SW-KK-01", ["IST-K1"], "kalite", 3),
    ("SW-HAT3-01", ["IST-07"], "kaynak", 3),
]

INCIDENTS = [
    ("Port bağlantısı sürekli düşüyor", "high", "open"),
    ("Kablo konnektörü hasarlı", "medium", "investigating"),
    ("IP çakışması şüphesi", "high", "waiting"),
    ("Etiket sahadaki kabloyla uyuşmuyor", "low", "open"),
    ("Switch portunda CRC hataları", "medium", "investigating"),
    ("Makine ağdan yanıt vermiyor", "high", "resolved"),
    ("Yavaş veri aktarımı", "low", "resolved"),
    ("Kablo sökülmüş bulundu", "medium", "cancelled"),
]


def _iso(dt):
    return dt.isoformat()


def seed_mock(path, seed=42):
    rnd = random.Random(seed)
    initialize(path)
    with closing_connection(path) as db, transaction(db):
        if db.execute("SELECT 1 FROM settings WHERE key=?", (MARKER,)).fetchone():
            raise SystemExit("Mock veri zaten yüklenmiş; tekrar eklenmedi.")
        manager = db.execute("SELECT id FROM users WHERE role='manager' AND active=1 ORDER BY id LIMIT 1").fetchone()
        if not manager:
            raise SystemExit("Önce bir sorumlu hesabı gerekli (python -m scripts.manage demo veya create-admin).")
        tech = db.execute("SELECT id FROM users WHERE role='technician' AND active=1 ORDER BY id LIMIT 1").fetchone() or manager
        mgr, tec = manager["id"], tech["id"]
        db.execute("INSERT INTO settings VALUES (?,?)", (MARKER, now()))

        loc = {r["code"].upper(): r["id"] for r in db.execute("SELECT id,code FROM locations")}
        if "TES-01" not in loc or "BLG-01" not in loc:
            fid = loc.get("TES-01") or db.execute("INSERT INTO locations(code,name,kind) VALUES ('TES-01','Üretim Tesisi','facility')").lastrowid
            loc["TES-01"] = fid
            if "BLG-01" not in loc:
                loc["BLG-01"] = db.execute("INSERT INTO locations(code,name,kind,parent_id) VALUES ('BLG-01','Üretim','area',?)", (fid,)).lastrowid
        for code, name, kind, parent in LOCATIONS:
            if code not in loc:
                loc[code] = db.execute("INSERT INTO locations(code,name,kind,parent_id) VALUES (?,?,?,?)", (code, name, kind, loc[parent])).lastrowid

        existing_codes = {r[0].upper() for r in db.execute("SELECT asset_code FROM devices")}
        stamp0 = datetime.now(timezone.utc) - timedelta(days=120)

        def add_device(code, name, kind, location, brand, model, desc):
            ts = _iso(stamp0 + timedelta(days=rnd.randint(0, 30)))
            return db.execute(
                "INSERT INTO devices(asset_code,name,device_type,location_id,brand,model,description,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (code, name, kind, location, brand, model, desc, ts, ts)).lastrowid

        # Switch'ler ve portları
        switch_ports = {}  # asset_code -> serbest uygun port id listesi
        for code, name, location, brand, model, count in SWITCHES:
            if code.upper() in existing_codes:
                continue
            did = add_device(code, name, "switch", loc[location], brand, model, "Mock envanter: yönetilebilir endüstriyel switch")
            db.executemany("INSERT INTO switch_ports(device_id,number) VALUES (?,?)", [(did, i) for i in range(1, count + 1)])
            existing_codes.add(code.upper())
        # Bazı portları arızalı / devre dışı işaretle
        for row in db.execute("SELECT d.asset_code, d.id FROM devices d WHERE d.device_type='switch'").fetchall():
            code, did = row["asset_code"], row["id"]
            if code in {s[0] for s in SWITCHES}:
                total = db.execute("SELECT max(number) FROM switch_ports WHERE device_id=?", (did,)).fetchone()[0]
                db.execute("UPDATE switch_ports SET suitability='disabled' WHERE device_id=? AND number=?", (did, total))
                if rnd.random() < 0.5:
                    db.execute("UPDATE switch_ports SET suitability='faulty' WHERE device_id=? AND number=?", (did, rnd.randint(2, total - 1)))
            switch_ports[code] = [r["id"] for r in db.execute(
                """SELECT p.id FROM switch_ports p WHERE p.device_id=? AND p.suitability='suitable'
                   AND NOT EXISTS (SELECT 1 FROM connections c WHERE c.port_id=p.id AND c.ended_at IS NULL)
                   ORDER BY p.number""", (did,))]

        # Kablolar
        max_label = 0
        for (label,) in db.execute("SELECT label FROM cables"):
            if label.upper().startswith("KBL-") and label[4:].isdigit():
                max_label = max(max_label, int(label[4:]))
        next_cable = [max_label + 1]

        def new_cable(kind="CAT6"):
            label = f"KBL-{next_cable[0]:04}"
            next_cable[0] += 1
            return db.execute("INSERT INTO cables(label,cable_type) VALUES (?,?)", (label, kind)).lastrowid

        def connect(iface, port, cable, started):
            cid = db.execute("INSERT INTO connections(interface_id,port_id,cable_id,started_at,created_by) VALUES (?,?,?,?,?)",
                             (iface, port, cable, _iso(started), mgr)).lastrowid
            db.execute("INSERT INTO connection_changes(new_connection_id,kind,reason,actor_id,created_at) VALUES (?,'create','Mock envanter kaydı',?,?)",
                       (cid, mgr, _iso(started)))
            return cid

        # Uplink'ler: dağıtım switch'lerini çekirdeğe bağla (fiber)
        core_ports = switch_ports.get("SW-CORE-01", [])
        uplink_n = 0
        for code, *_ in SWITCHES[1:]:
            sid = db.execute("SELECT id FROM devices WHERE asset_code=?", (code,)).fetchone()["id"]
            if not core_ports:
                break
            iface = db.execute("INSERT INTO network_interfaces(device_id,name) VALUES (?,'Uplink-1')", (sid,)).lastrowid
            connect(iface, core_ports.pop(), new_cable("Fiber OM3"), stamp0 + timedelta(days=31))
            uplink_n += 1

        # Makineler, arayüzler ve bağlantılar
        counters = {}
        for (code,) in db.execute("SELECT asset_code FROM devices"):
            pre, _, num = code.upper().partition("-")
            if num.isdigit():
                counters[pre] = max(counters.get(pre, 0), int(num))
        ip_counter = [100]
        machines, conns = [], []
        for sw_code, locs, group, count in PLAN:
            ports = switch_ports.get(sw_code, [])
            for i in range(count):
                prefix, name, brand, model = rnd.choice(MACHINE_TYPES[group])
                counters[prefix] = counters.get(prefix, 0) + 1
                code = f"{prefix}-{counters[prefix]:03}"
                did = add_device(code, name, "machine", loc[locs[i % len(locs)]], brand, model, "Mock envanter kaydı")
                machines.append(did)
                n_if = 2 if rnd.random() < 0.2 else 1
                for k in range(1, n_if + 1):
                    ip_counter[0] += 1
                    octet3, octet4 = 20 + ip_counter[0] // 250, ip_counter[0] % 250 + 2
                    mac = "00:1B:44:" + ":".join(f"{rnd.randint(0, 255):02X}" for _ in range(3))
                    iface = db.execute("INSERT INTO network_interfaces(device_id,name,ip,mac) VALUES (?,?,?,?)",
                                       (did, f"Ethernet-{k}", f"192.168.{octet3}.{octet4}", mac)).lastrowid
                    # Arayüzlerin ~%10'u bilinçli olarak bağlantısız bırakılır (eksik kayıt senaryosu)
                    if ports and rnd.random() > 0.1:
                        started = stamp0 + timedelta(days=rnd.randint(32, 110), hours=rnd.randint(0, 23))
                        conns.append((connect(iface, ports.pop(0), new_cable(rnd.choice(["CAT6", "CAT6", "CAT6A", "CAT5e"])), started), started))

        # Yedek kablolar (stokta, bağlı değil)
        for _ in range(8):
            new_cable()

        # Saha doğrulamaları
        verified = mismatch = 0
        for cid, started in conns:
            r = rnd.random()
            when = _iso(started + timedelta(days=rnd.randint(1, 5)))
            if r < 0.55:
                db.execute("INSERT INTO field_verifications(connection_id,result,note,actor_id,created_at) VALUES (?,'verified','Etiket ve port sahada kontrol edildi',?,?)", (cid, tec, when))
                verified += 1
            elif r < 0.62:
                db.execute("INSERT INTO field_verifications(connection_id,result,note,actor_id,created_at) VALUES (?,'mismatch','Kablo etiketi kayıtla uyuşmuyor',?,?)", (cid, tec, when))
                mismatch += 1

        # Bağlantı taşıma geçmişi: birkaç bağlantıyı başka porta taşı
        moved = 0
        for cid, started in rnd.sample(conns, min(4, len(conns))):
            row = db.execute("SELECT c.*, p.device_id FROM connections c JOIN switch_ports p ON p.id=c.port_id WHERE c.id=?", (cid,)).fetchone()
            sw_code = db.execute("SELECT asset_code FROM devices WHERE id=?", (row["device_id"],)).fetchone()["asset_code"]
            free = switch_ports.get(sw_code, [])
            if not free:
                continue
            end = started + timedelta(days=3)
            db.execute("UPDATE connections SET ended_at=? WHERE id=?", (_iso(end), cid))
            nid = db.execute("INSERT INTO connections(interface_id,port_id,cable_id,started_at,created_by) VALUES (?,?,?,?,?)",
                             (row["interface_id"], free.pop(0), row["cable_id"], _iso(end), tec)).lastrowid
            db.execute("INSERT INTO connection_changes(old_connection_id,new_connection_id,kind,reason,actor_id,created_at) VALUES (?,?,'move','Arızalı port nedeniyle taşındı',?,?)",
                       (cid, nid, tec, _iso(end)))
            moved += 1

        # Arızalar ve müdahaleler
        for title, priority, status in INCIDENTS:
            device = rnd.choice(machines)
            created = datetime.now(timezone.utc) - timedelta(days=rnd.randint(0, 20), hours=rnd.randint(1, 20))
            resolved = _iso(created + timedelta(hours=rnd.randint(2, 30))) if status == "resolved" else None
            iid = db.execute(
                "INSERT INTO incidents(device_id,title,description,priority,status,assigned_to,created_by,created_at,resolved_at,resolution) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (device, title, "Mock saha bildirimi. Bağlantı, kablo ve port kontrolü gerekli.", priority, status,
                 tec if status != "cancelled" else None, mgr, _iso(created), resolved,
                 "Kablo değiştirildi, bağlantı doğrulandı" if resolved else "")).lastrowid
            if status in ("investigating", "waiting", "resolved"):
                db.execute("INSERT INTO interventions(incident_id,note,actor_id,created_at) VALUES (?,?,?,?)",
                           (iid, "Sahaya gidildi, port LED'leri ve kablo kontrol edildi.", tec, _iso(created + timedelta(hours=1))))

    n_sw = len(SWITCHES)
    print(f"Mock veri yüklendi: {n_sw} yeni switch, {len(machines)} makine, {len(conns) + uplink_n} bağlantı "
          f"({uplink_n} uplink), {verified} doğrulama, {mismatch} uyuşmazlık, {moved} taşıma, {len(INCIDENTS)} arıza.")
