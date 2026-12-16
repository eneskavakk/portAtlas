# Uygulama içi tarama, bağımsız collector ile aynı okuma ve mutabakat kodunu kullanır.
import asyncio
from contextlib import contextmanager
import logging
import secrets
import sqlite3
import threading
from pathlib import Path
from cryptography.fernet import InvalidToken
from backend.db.database import audit, closing_connection, now, transaction
from backend.discovery_schemas import RunInput
from backend.errors import DomainError, require
from backend.security import token_hash
from backend.services import discovery, scan_targets
from collector.portatlas_collector import EngineStartError, build_snapshot, walk_switch

_guard = threading.Lock()
_running = set()
DUE = """t.enabled=1 AND d.active=1 AND d.device_type='switch' AND t.last_status<>'running'
         AND (t.last_attempt_at IS NULL OR julianday(t.last_attempt_at)+t.interval_minutes/1440.0 <= julianday(?))"""
INTERRUPTED = "Sunucu kapandığı için tarama yarıda kaldı."
NO_KEYS = "Önce Düzenle ile iki SNMPv3 anahtarını da girin."
NO_REPLY = "Switch’ten SNMPv3 yanıtı alınamadı. Yönetim ağı bağlantısını, erişim iznini ve SNMP ayarlarını kontrol edin."
INVALID = "Geçerli port veya MAC bilgisi alınamadı. Port eşlemesini kontrol edin."


# Kilit yalnızca çalışan hedefler kümesine erişimi korur, farklı switch'ler birbirini beklemez.
@contextmanager
def reserve(db_path, target_id, message="Bu switch zaten taranıyor."):
    key = (Path(db_path).resolve(), target_id)
    with _guard:
        require(key not in _running, message)
        _running.add(key)
    try:
        yield
    finally:
        with _guard:
            _running.remove(key)


# Uygulama içi kimliğin sadece rastgele özetini saklar, dışarıya token üretmez.
def internal_token(db, actor):
    row = db.execute("SELECT id FROM collector_tokens WHERE kind='internal'").fetchone()
    if row:
        return row["id"]
    token_id = db.execute("""INSERT INTO collector_tokens(kind,name,token_hash,created_by,created_at)
        VALUES ('internal','PortAtlas',?,?,?)""", (token_hash(secrets.token_urlsafe(32)), actor, now())).lastrowid
    audit(db, "collector_token", token_id, "create", None, {"kind": "internal"}, "Dahili tarama kimliği", actor)
    return token_id


# Zamanlanmış işlemleri ayarı oluşturan hesapla ilişkilendirir, tetikleyiciyi ayrıca belirtir.
def record_status(db, target, actor_id, status, **details):
    db.execute("UPDATE scan_targets SET last_status=?,last_error=? WHERE id=?", (status, details.get("error"), target["id"]))
    reason = "Zamanlanmış tarama" if actor_id is None else "Elle tarama"
    audit(db, "scan_target", target["id"], "scan_" + status, {"status": target["last_status"]},
          {"status": status, **details}, reason, actor_id or target["created_by"])


# Önceki süreçten kalan yarım okumaları başarısız olarak kapatır.
def recover_running(db_path):
    with closing_connection(db_path) as db, transaction(db):
        for row in db.execute("SELECT * FROM scan_targets WHERE last_status='running'").fetchall():
            record_status(db, row, None, "error", error=INTERRUPTED)


# Etkin ve vadesi gelen hedefleri önce en eski denemeden başlayarak seçer.
def due_targets(db_path):
    with closing_connection(db_path) as db:
        return [r[0] for r in db.execute("""SELECT t.id FROM scan_targets t JOIN devices d ON d.id=t.switch_id
            WHERE """ + DUE + " ORDER BY t.last_attempt_at,t.id", (now(),))]


# Sırada bekleyen hedef elle taranmış veya kapatılmış olabilir, vadesini işlem içinde tekrar denetler.
def begin_scan(db, target_id, actor_id, scheduled):
    with transaction(db):
        sql = scan_targets.TARGETS + " WHERE t.id=?"
        if scheduled:
            row = db.execute(sql + " AND " + DUE, (target_id, now())).fetchone()
            if row is None:
                return None
        else:
            row = db.execute(sql, (target_id,)).fetchone()
        require(row is not None, "Tarama hedefi bulunamadı.", 404, "not_found")
        require(row["switch_active"], "Etkin bir switch seçin.", 422, "validation_error")
        scan_targets.check_idle(row)
        stamp = now()
        db.execute("UPDATE scan_targets SET last_attempt_at=? WHERE id=?", (stamp, target_id))
        record_status(db, row, actor_id, "running", attempt=stamp)
        return dict(row) | {"last_status": "running"}


# Anahtarları yalnızca okuma için çözer, SNMP hatalarının ham içeriğini API'ye veya günlüğe taşımaz.
async def read_snapshot(target):
    require(target["auth_key_enc"] and target["priv_key_enc"], NO_KEYS, 422, "missing_keys")
    box = scan_targets.cipher()
    try:
        auth = box.decrypt(target["auth_key_enc"]).decode()
        priv = box.decrypt(target["priv_key_enc"]).decode()
    except (InvalidToken, UnicodeError):
        raise DomainError(scan_targets.KEY_ERROR, 500, "key_error") from None
    data = scan_targets.public(target)
    switch = {k: data[k] for k in ("host", "port_mode", "port_map", "uplink_ports", "ignore_if_prefixes", "read_arp")}
    switch.update(asset_code=data["switch_code"], port=data["snmp_port"],
                  snmp={"user": data["snmp_user"], "auth_protocol": data["auth_protocol"], "priv_protocol": data["priv_protocol"]})
    try:
        async with asyncio.timeout(90):
            walks = await walk_switch(switch, auth_key=auth, priv_key=priv)
    except EngineStartError:
        raise DomainError("Sunucuda SNMP motoru başlatılamadı. Kurulu SNMP paketlerini kontrol edin.", 500, "snmp_engine_error") from None
    except Exception:
        raise DomainError(NO_REPLY, 502, "snmp_error") from None
    try:
        return RunInput.model_validate(build_snapshot(switch, walks))
    except (ValueError, TypeError, KeyError, IndexError):
        raise DomainError(INVALID, 502, "snapshot_error") from None


# Ağ beklemesini iki kısa yazma işleminin arasında yapar, sonuçla gözlemleri birlikte kaydeder.
async def run_scan(db_path, target_id, actor_id=None, scheduled=False):
    with reserve(db_path, target_id), closing_connection(db_path) as db:
        target = begin_scan(db, target_id, actor_id, scheduled)
        if target is None:
            return
        try:
            snapshot = await read_snapshot(target)
            with transaction(db):
                switch = db.execute("SELECT asset_code,active FROM devices WHERE id=?", (target["switch_id"],)).fetchone()
                require(switch["active"] and switch["asset_code"] == snapshot.switch_asset_code, "Cihaz değişti. Güncel kaydı açın.")
                token = internal_token(db, actor_id or target["created_by"])
                result = discovery.ingest_run(db, token, snapshot, scan_target_id=target_id)
                db.execute("UPDATE scan_targets SET last_run_id=?,last_success_at=? WHERE id=?", (result["run_id"], now(), target_id))
                record_status(db, target, actor_id, "ok", **result)
                return result
        except asyncio.CancelledError:
            with transaction(db):
                record_status(db, target, actor_id, "error", error=INTERRUPTED)
            raise
        except Exception as exc:
            if isinstance(exc, DomainError):
                error = exc if exc.code != "validation_error" else DomainError(INVALID, 502, "snapshot_error")
            else:
                error = DomainError("Tarama sonucu kaydedilemedi.", 500, "scan_error")
            with transaction(db):
                record_status(db, target, actor_id, "error", error=error.message)
            raise error from None


# FastAPI'nin eşzamanlı uçları ve komut satırı için tek hedef tarama giriş noktası.
def scan_target(db_path, target_id, actor_id=None):
    return asyncio.run(run_scan(db_path, target_id, actor_id))


# Vadesi gelen switch'leri sırayla okur, bir hedefin hatası kalanları engellemez.
async def scheduler(db_path):
    while True:
        try:
            for target_id in await asyncio.to_thread(due_targets, db_path):
                try:
                    await run_scan(db_path, target_id, scheduled=True)
                except DomainError:
                    continue
        except sqlite3.Error:
            logging.warning("Tarama zamanlayıcısı veritabanına erişemedi.")
        await asyncio.sleep(30)
