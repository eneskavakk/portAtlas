# Switch portunu SNMPv3 SET ile yönetimsel olarak açar veya kapatır; her deneme gerekçesiyle kaydedilir.
import asyncio
from cryptography.fernet import InvalidToken
from backend.db.database import audit, closing_connection, now, rows, transaction
from backend.errors import DomainError, require
from backend.services import scan_targets
from backend.services.scanner import reserve
from collector.portatlas_collector import EngineStartError, set_port_admin

NO_REPLY = "Switch’ten SNMPv3 yanıtı alınamadı. Yönetim ağı bağlantısını ve yazma kullanıcısının ayarlarını kontrol edin."
DENIED = "Switch yazma isteğini reddetti. Yazma kullanıcısının SNMP görünümünün ifAdminStatus nesnesini kapsadığını kontrol edin."
UNMAPPED = "Port switch arayüzleriyle eşleştirilemedi. Port eşlemesini kontrol edin."
UNVERIFIED = "Switch komutu kabul etti ancak port durumu beklenen değere geçmedi."
BUSY = "Bu switch’te başka bir port işlemi sürüyor."


# İşlem öncesi bütün iş kurallarını denetler, anahtarları yalnızca bu işlem için çözer.
def prepare(db, switch_id, number, enabled):
    row = db.execute(scan_targets.TARGETS + " WHERE t.switch_id=?", (switch_id,)).fetchone()
    require(row is not None, "Bu switch için tarama hedefi tanımlı değil.", 404, "not_found")
    target = scan_targets.public(row)
    require(target["switch_active"], "Etkin bir switch seçin.", 422, "validation_error")
    require(target["port_control"], "Bu switch için port kontrolü kapalı. Önce hedef ayarlarından etkinleştirin.", 409, "port_control_disabled")
    require(row["write_auth_key_enc"] and row["write_priv_key_enc"] and target["write_user"],
            "Port kontrolü için yazma kullanıcısı ve anahtarları eksik.", 422, "missing_keys")
    require(db.execute("SELECT 1 FROM switch_ports WHERE device_id=? AND number=?", (switch_id, number)).fetchone(),
            "Port switch kaydında bulunamadı.", 404, "not_found")
    # Uplink kapatılırsa switch'e ve arkasındaki hatlara erişim kesilir; açma işlemine izin verilir.
    require(enabled or number not in target["uplink_ports"],
            "Uplink portları PortAtlas’tan kapatılamaz: switch yönetim erişimi kesilebilir.", 422, "uplink_protected")
    box = scan_targets.cipher()
    try:
        auth = box.decrypt(row["write_auth_key_enc"]).decode()
        priv = box.decrypt(row["write_priv_key_enc"]).decode()
    except (InvalidToken, UnicodeError):
        raise DomainError(scan_targets.KEY_ERROR, 500, "key_error") from None
    switch = {k: target[k] for k in ("host", "port_mode", "port_map", "ignore_if_prefixes")}
    switch.update(asset_code=target["switch_code"], port=target["snmp_port"],
                  snmp={"user": target["write_user"], "auth_protocol": target["auth_protocol"], "priv_protocol": target["priv_protocol"]})
    return target, switch, auth, priv


# Ham SNMP hata metni API'ye ve günlüğe taşınmaz; kullanıcıya yapılacak kontrolü söyleyen mesaj döner.
async def send(switch, number, enabled, auth, priv):
    try:
        async with asyncio.timeout(30):
            return await set_port_admin(switch, number, enabled, auth, priv)
    except EngineStartError:
        raise DomainError("Sunucuda SNMP motoru başlatılamadı. Kurulu SNMP paketlerini kontrol edin.", 500, "snmp_engine_error") from None
    except PermissionError:
        raise DomainError(DENIED, 502, "snmp_denied") from None
    except LookupError:
        raise DomainError(UNMAPPED, 502, "port_map_error") from None
    except Exception:
        raise DomainError(NO_REPLY, 502, "snmp_error") from None


# Denemeyi işlem tablosuna ve denetim günlüğüne aynı işlemde yazar.
def record(db, switch_id, number, enabled, reason, actor_id, result=None, error=None):
    action = "enable" if enabled else "disable"
    result = result or {}
    with transaction(db):
        action_id = db.execute("""INSERT INTO port_admin_actions(switch_id,port_number,if_index,action,reason,status,admin_status,oper_status,error,actor_id,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (switch_id, number, result.get("if_index"), action, reason, "error" if error else "ok",
                                               result.get("admin_status"), result.get("oper_status"), error, actor_id, now())).lastrowid
        audit(db, "switch_port_admin", action_id, "port_" + action, None,
              {"switch_id": switch_id, "port": number, "status": "error" if error else "ok", **result, **({"error": error} if error else {})},
              reason, actor_id)
    return action_id


# Tek port için açma/kapatma uygular ve sonucu switch'ten tekrar okunan durumla doğrular.
async def change_port(db_path, switch_id, number, enabled, reason, actor_id):
    with closing_connection(db_path) as db:
        target, switch, auth, priv = prepare(db, switch_id, number, enabled)
        with reserve(db_path, ("port", target["id"]), BUSY):
            try:
                result = await send(switch, number, enabled, auth, priv)
            except DomainError as error:
                record(db, switch_id, number, enabled, reason, actor_id, error=error.message)
                raise
            expected = "up" if enabled else "down"
            if result["admin_status"] not in (expected, "unknown"):
                record(db, switch_id, number, enabled, reason, actor_id, result, UNVERIFIED)
                raise DomainError(UNVERIFIED, 502, "unverified")
            action_id = record(db, switch_id, number, enabled, reason, actor_id, result)
    return {"id": action_id, "port": number, "action": "enable" if enabled else "disable", **result}


# FastAPI'nin eşzamanlı uçları için giriş noktası.
def apply(db_path, switch_id, number, enabled, reason, actor_id):
    return asyncio.run(change_port(db_path, switch_id, number, enabled, reason, actor_id))


# Switch'teki port işlemlerini en yeniden eskiye listeler.
def history(db, switch_id, limit=200):
    return rows(db, """SELECT a.id,a.port_number,a.if_index,a.action,a.reason,a.status,a.admin_status,a.oper_status,a.error,
        a.created_at,u.name actor_name FROM port_admin_actions a JOIN users u ON u.id=a.actor_id
        WHERE a.switch_id=? ORDER BY a.id DESC LIMIT ?""", (switch_id, limit))
