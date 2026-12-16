# Switch tarama hedeflerinin şifreli saklanması ve anahtarsız API görünümleri.
import json
import os
import threading
from cryptography.fernet import Fernet
from backend.db.database import ROOT, audit, now, rows
from backend.errors import DomainError, require

KEY_FILE = ROOT / "data/secret.key"
_key_lock = threading.Lock()
TARGETS = """SELECT t.*,d.asset_code switch_code,d.name switch_name,d.active switch_active
             FROM scan_targets t JOIN devices d ON d.id=t.switch_id"""
KEY_ERROR = "SNMP anahtarları açılamadı. Sunucunun ana anahtarını kontrol edin."


# Ana anahtarı veritabanından ayrı tutar ve mevcut dosyanın üzerine yazmaz.
def cipher():
    key = os.getenv("PORTATLAS_SECRET_KEY")
    try:
        if not key:
            with _key_lock:
                KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
                if not KEY_FILE.exists():
                    with os.fdopen(os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
                        file.write(Fernet.generate_key())
                key = KEY_FILE.read_bytes().strip()
        return Fernet(key)
    except (OSError, ValueError):
        raise DomainError(KEY_ERROR, 500, "key_error") from None


# Şifreli değerleri de dışarıya vermeden hedefi JSON yanıtına ve denetim kaydına hazırlar.
def public(row):
    data = dict(row)
    for field in ("auth_key", "priv_key", "write_auth_key", "write_priv_key"):
        data[field + "_set"] = bool(data.pop(field + "_enc", None))
    for field, column in (("port_map", "port_map_json"), ("ignore_if_prefixes", "ignore_prefixes_json"), ("uplink_ports", "uplink_ports_json")):
        data[field] = json.loads(data.pop(column))
    for field in ("enabled", "read_arp", "switch_active", "port_control"):
        data[field] = bool(data.get(field))
    return data


# Hedefleri switch koduna göre listeler.
def targets(db):
    return [public(r) for r in rows(db, TARGETS + " ORDER BY d.asset_code")]


# Switch kimliğinden hedefe ulaşır, silinmiş hedefi işlemden önce reddeder.
def by_switch(db, switch_id):
    row = db.execute(TARGETS + " WHERE t.switch_id=?", (switch_id,)).fetchone()
    require(row is not None, "Tarama hedefi bulunamadı.", 404, "not_found")
    return public(row)


# Okuma devam ederken ayarların değişmesini veya hedefin silinmesini önler.
def check_idle(row):
    require(row["last_status"] != "running", "Bu switch zaten taranıyor.")


# Açık işlem içinde portları ve sürümü doğrular, yalnızca girilen anahtarları yeniler.
def save_target(db, switch_id, data, actor):
    switch = db.execute("SELECT device_type,active FROM devices WHERE id=?", (switch_id,)).fetchone()
    require(switch is not None, "Kayıt bulunamadı.", 404, "not_found")
    require(switch["device_type"] == "switch" and switch["active"], "Etkin bir switch seçin.", 422, "validation_error")
    old = db.execute(TARGETS + " WHERE t.switch_id=?", (switch_id,)).fetchone()
    require(data.version == (old["version"] if old else None), "Kayıt değişti. Güncel bilgileri açıp tekrar deneyin.")
    if old:
        check_idle(old)
    ports = {r[0] for r in db.execute("SELECT number FROM switch_ports WHERE device_id=?", (switch_id,))}
    require(set(data.uplink_ports).union(data.port_map.values()) <= ports,
            "Uplink ve eşleme için switch üzerinde kayıtlı portları seçin.", 422, "validation_error")
    require(len(set(data.port_map.values())) == len(data.port_map), "Aynı porta birden fazla eşleme yapılamaz.", 422, "validation_error")
    keys = {}
    for field in ("auth_key", "priv_key", "write_auth_key", "write_priv_key"):
        keys[field] = old[field + "_enc"] if old else None
        value = getattr(data, field)
        if value:
            keys[field] = cipher().encrypt(value.get_secret_value().encode()).decode()
    auth, priv = keys["auth_key"], keys["priv_key"]
    require(not data.enabled or (auth and priv), "Otomatik tarama için iki SNMP anahtarını da tanımlayın.", 422, "validation_error")
    write_user = data.write_user.strip()
    if data.port_control:
        require(write_user and keys["write_auth_key"] and keys["write_priv_key"],
                "Port kontrolü için yazma kullanıcısını ve iki yazma anahtarını da tanımlayın.", 422, "validation_error")
        require(write_user != data.snmp_user.strip(), "Yazma kullanıcısı okuma kullanıcısından farklı olmalıdır.", 422, "validation_error")
    stamp = now()
    db.execute("""INSERT INTO scan_targets(switch_id,host,snmp_port,snmp_user,auth_protocol,priv_protocol,auth_key_enc,priv_key_enc,
        port_mode,port_map_json,ignore_prefixes_json,uplink_ports_json,read_arp,interval_minutes,enabled,
        port_control,write_user,write_auth_key_enc,write_priv_key_enc,created_by,created_at,updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(switch_id) DO UPDATE SET host=excluded.host,snmp_port=excluded.snmp_port,snmp_user=excluded.snmp_user,
        auth_protocol=excluded.auth_protocol,priv_protocol=excluded.priv_protocol,auth_key_enc=excluded.auth_key_enc,
        priv_key_enc=excluded.priv_key_enc,port_mode=excluded.port_mode,port_map_json=excluded.port_map_json,
        ignore_prefixes_json=excluded.ignore_prefixes_json,uplink_ports_json=excluded.uplink_ports_json,read_arp=excluded.read_arp,
        interval_minutes=excluded.interval_minutes,enabled=excluded.enabled,port_control=excluded.port_control,
        write_user=excluded.write_user,write_auth_key_enc=excluded.write_auth_key_enc,write_priv_key_enc=excluded.write_priv_key_enc,
        updated_at=excluded.updated_at,version=version+1""",
        (switch_id, data.host, data.snmp_port, data.snmp_user, data.auth_protocol, data.priv_protocol, auth, priv,
         data.port_mode, json.dumps(data.port_map), json.dumps(data.ignore_if_prefixes), json.dumps(data.uplink_ports),
         data.read_arp, data.interval_minutes, data.enabled, data.port_control, write_user,
         keys["write_auth_key"], keys["write_priv_key"], actor, stamp, stamp))
    result = by_switch(db, switch_id)
    audit(db, "scan_target", result["id"], "update" if old else "create", public(old) if old else None, result,
          "Tarama ayarları kaydedildi", actor)
    return result


# Geçmiş çalışmaları koruyarak hedefi ve anahtarlarını siler.
def delete_target(db, switch_id, actor):
    old = by_switch(db, switch_id)
    check_idle(old)
    db.execute("DELETE FROM scan_targets WHERE id=?", (old["id"],))
    audit(db, "scan_target", old["id"], "delete", old, None, "Tarama hedefi silindi", actor)
    return {"ok": True}
