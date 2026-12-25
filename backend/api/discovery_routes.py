# Keşif API'si: collector token'ları, gözlem alımı, uyuşmazlık kuyruğu ve sorumlu kararları.
import json
import secrets
from fastapi import APIRouter, Depends, Query, Request
from backend.api.routes import database, authenticated, manager, get_record, audit
from backend.db.database import now, rows, transaction
from backend.discovery_schemas import RunInput, TokenInput, DecisionInput, TargetInput, PortAdminInput
from backend.errors import require
from backend.security import token_hash
from backend.services import discovery, scanner, scan_targets, port_control
from backend.services.connections import apply_connection_change

router = APIRouter(prefix="/api/discovery", tags=["Discovery"])


# Collector isteğini Bearer token ile doğrular; token yalnızca gözlem yazma ucunda geçerlidir, oturum çerezi kabul edilmez.
def collector(request: Request, db=Depends(database)):
    header = request.headers.get("Authorization", "")
    require(header.startswith("Bearer ") and len(header) > 7, "Collector anahtarı gerekli.", 401, "unauthorized")
    # Token'ı oluşturan hesap pasife alınırsa token da kullanılamaz.
    token = db.execute("""SELECT t.* FROM collector_tokens t JOIN users u ON u.id=t.created_by
        WHERE t.kind='collector' AND t.token_hash=? AND t.revoked_at IS NULL AND u.active=1""", (token_hash(header[7:].strip()),)).fetchone()
    require(token is not None, "Collector anahtarı geçersiz veya iptal edilmiş.", 401, "unauthorized")
    return dict(token)


# Switch'ler, son çalışmalar ve uyuşmazlık kuyruğu; token listesi yalnızca sorumluya gösterilir.
@router.get("/overview")
def overview(user=Depends(authenticated), db=Depends(database)):
    data = discovery.overview(db)
    data["tokens"] = rows(db, """SELECT t.id,t.name,t.created_at,t.last_used_at,t.revoked_at,u.name created_by_name
        FROM collector_tokens t JOIN users u ON u.id=t.created_by WHERE t.kind='collector' ORDER BY t.id DESC""") if user["role"] == "manager" else []
    return data


# Teknisyenler dahil oturum açmış kullanıcılar hedeflerin anahtarsız görünümünü okuyabilir.
@router.get("/targets")
def list_targets(user=Depends(authenticated), db=Depends(database)):
    return scan_targets.targets(db)


# Bir switch için tarama ayarlarını oluşturur veya sürüm kontrolüyle günceller.
@router.put("/targets/{switch_id}")
def put_target(switch_id: int, data: TargetInput, user=Depends(manager), db=Depends(database)):
    with transaction(db):
        return scan_targets.save_target(db, switch_id, data, user["id"])


# Zamanlama kapalı olsa da sorumlu tek bir okuma başlatabilir.
@router.post("/targets/{switch_id}/scan")
def scan_now(switch_id: int, request: Request, user=Depends(manager), db=Depends(database)):
    target = scan_targets.by_switch(db, switch_id)
    return scanner.scan_target(request.app.state.db_path, target["id"], user["id"])


# Portu switch üzerinde yönetimsel olarak açar veya kapatır; yalnızca sorumlu, gerekçeyle ve uplink dışında.
@router.post("/targets/{switch_id}/ports/{number}/admin")
def port_admin(switch_id: int, number: int, data: PortAdminInput, request: Request, user=Depends(manager)):
    require(0 < number <= 1024, "Port switch kaydında bulunamadı.", 404, "not_found")
    return port_control.apply(request.app.state.db_path, switch_id, number, data.enabled, data.reason.strip(), user["id"])


# Switch'teki port açma/kapatma geçmişi; oturum açmış herkes okuyabilir.
@router.get("/targets/{switch_id}/port-actions")
def port_actions(switch_id: int, user=Depends(authenticated), db=Depends(database)):
    return port_control.history(db, switch_id)


# Hedefi geçmiş çalışmaları silmeden kaldırır.
@router.delete("/targets/{switch_id}")
def remove_target(switch_id: int, user=Depends(manager), db=Depends(database)):
    with transaction(db):
        return scan_targets.delete_target(db, switch_id, user["id"])


# Yeni collector token'ı üretir; düz değer yalnızca bu yanıtta döner, veritabanında özeti saklanır.
@router.post("/tokens", status_code=201)
def create_token(data: TokenInput, user=Depends(manager), db=Depends(database)):
    token = "pa_col_" + secrets.token_urlsafe(32)
    with transaction(db):
        id = db.execute("INSERT INTO collector_tokens(name,token_hash,created_by,created_at) VALUES (?,?,?,?)",
                        (data.name, token_hash(token), user["id"], now())).lastrowid
        audit(db, "collector_token", id, "create", None, {"name": data.name}, "Collector anahtarı oluşturuldu", user["id"])
    return {"id": id, "token": token}


# Token'ı kalıcı olarak iptal eder; iptal edilen token tekrar etkinleştirilemez.
@router.post("/tokens/{id}/revoke")
def revoke_token(id: int, user=Depends(manager), db=Depends(database)):
    with transaction(db):
        token = get_record(db, "collector_tokens", id)
        require(token["kind"] == "collector", "Kayıt bulunamadı.", 404, "not_found")
        require(token["revoked_at"] is None, "Anahtar zaten iptal edilmiş.")
        db.execute("UPDATE collector_tokens SET revoked_at=?,revoked_by=? WHERE id=?", (now(), user["id"], id))
        audit(db, "collector_token", id, "revoke", {"name": token["name"]}, None, "Collector anahtarı iptal edildi", user["id"])
    return {"ok": True}


# Oturum açan her iki role de kayıtlı taramaları en yeniden eskiye gösterir.
@router.get("/runs")
def runs(page: int = Query(1, ge=1), anchor: int | None = Query(None, ge=1, le=2**63-1),
         switch_id: int | None = Query(None, ge=1, le=2**63-1), user=Depends(authenticated), db=Depends(database)):
    return discovery.run_history(db, page, anchor, switch_id)


# Uyuşmazlık oluşmasa da tek taramadaki tüm port ve MAC gözlemlerini döndürür.
@router.get("/runs/{run_id}")
def run_detail(run_id: int, user=Depends(authenticated), db=Depends(database)):
    require(0 < run_id < 2**63, "Tarama sonucu bulunamadı.", 404, "not_found")
    return discovery.run_detail(db, run_id)


# Collector'dan tek switch anlık görüntüsünü alır; yalnızca gözlem ve uyuşmazlık tablolarına yazar.
@router.post("/runs", status_code=201)
def ingest(data: RunInput, token=Depends(collector), db=Depends(database)):
    with transaction(db):
        return discovery.ingest_run(db, token["id"], data)


# Tek uyuşmazlık kalemini kayıtlı bağlantı bağlamıyla getirir.
@router.get("/items/{id}")
def item(id: int, user=Depends(authenticated), db=Depends(database)):
    found = discovery.items(db, "r.id=?", (id,))
    require(found, "Kayıt bulunamadı.", 404, "not_found")
    return found[0]


# Kalemin gösterdiği switch portunu kayıttaki port kimliğine çevirir.
def observed_port(db, item):
    port = db.execute("SELECT id FROM switch_ports WHERE device_id=? AND number=?", (item["switch_id"], item["port_number"])).fetchone()
    require(port is not None, "Gözlenen port switch kaydında bulunamadı.", 404, "not_found")
    return port["id"]


# Kabul edilen kalemi, normal bağlantı işlemleriyle aynı kurallardan geçirerek kayda uygular.
def apply_accept(db, item, data, user):
    reason = f"Keşif uyuşmazlığı #{item['id']}: {data.reason}"
    kind = item["kind"]
    if kind == "link_down":
        require(item["interface_id"] is not None and item["connection_id"] is not None, "Kalemde bağlantı bilgisi yok.")
        result = apply_connection_change(db, {"kind": "terminate", "reconciliation_item_id": item["id"], "interface_id": item["interface_id"], "expected_connection_id": item["connection_id"],
                                              "port_id": None, "cable_id": None, "reason": reason}, user["id"])
        return {"changes": [result["change_id"]]}
    port_id = observed_port(db, item)
    if kind == "moved":
        current = db.execute("SELECT * FROM connections WHERE interface_id=? AND ended_at IS NULL", (item["interface_id"],)).fetchone()
        require(current is not None and current["id"] == item["connection_id"], "Bağlantı kalem açıldıktan sonra değişti. Yeni taramayı bekleyin veya kalemi reddedin.")
        cable_id = data.cable_id or current["cable_id"]
        base = {"reconciliation_item_id": item["id"], "interface_id": item["interface_id"], "reason": reason}
        # Kablo aynıysa tek port taşıma; kablo da değiştiyse sonlandırma ve yeni bağlantı olarak iki ayrı geçmiş kaydı oluşur.
        if cable_id == current["cable_id"]:
            result = apply_connection_change(db, {**base, "kind": "move", "expected_connection_id": current["id"], "port_id": port_id, "cable_id": cable_id}, user["id"])
            return {"changes": [result["change_id"]], "connection_id": result["connection_id"]}
        ended = apply_connection_change(db, {**base, "kind": "terminate", "expected_connection_id": current["id"], "port_id": None, "cable_id": None}, user["id"])
        created = apply_connection_change(db, {**base, "kind": "create", "expected_connection_id": None, "port_id": port_id, "cable_id": cable_id}, user["id"])
        return {"changes": [ended["change_id"], created["change_id"]], "connection_id": created["connection_id"]}
    require(data.cable_id is not None, "Bağlantıyı kaydetmek için kablo seçin.", 422, "validation_error")
    interface_id = item["interface_id"]
    result = {}
    if kind == "unknown_device":
        require((data.device_id is None) != (data.new_device is None), "Var olan bir makine seçin veya yeni makine bilgisi girin.", 422, "validation_error")
        # Kalem açıldıktan sonra MAC elle kaydedilmiş olabilir; aynı MAC ikinci arayüze yazılmaz.
        require(not db.execute("SELECT 1 FROM network_interfaces WHERE upper(mac)=?", (item["mac"],)).fetchone(), "Bu MAC adresi artık kayıtlı. Yeni taramayı bekleyin veya kalemi reddedin.")
        device_id = data.device_id
        if data.new_device:
            d = data.new_device
            get_record(db, "locations", d.location_id)
            stamp = now()
            device_id = db.execute("INSERT INTO devices(asset_code,name,device_type,location_id,brand,model,description,created_at,updated_at) VALUES (?,?,'machine',?,?,?,?,?,?)",
                                   (d.asset_code, d.name, d.location_id, d.brand, d.model, f"Keşif uyuşmazlığı #{item['id']} üzerinden oluşturuldu", stamp, stamp)).lastrowid
            audit(db, "device", device_id, "create", None, {**d.model_dump(), "device_type": "machine"}, reason, user["id"])
            result["device_id"] = device_id
        device = get_record(db, "devices", device_id)
        require(device["device_type"] == "machine" and device["active"], "Arayüz kullanımda olan bir makineye ait olmalıdır.")
        interface_id = db.execute("INSERT INTO network_interfaces(device_id,name,ip,mac) VALUES (?,?,?,?)", (device_id, data.interface_name, item["ip"], item["mac"])).lastrowid
        audit(db, "interface", interface_id, "create", None, {"device_id": device_id, "name": data.interface_name, "ip": item["ip"], "mac": item["mac"]}, reason, user["id"])
        result["interface_id"] = interface_id
    created = apply_connection_change(db, {"kind": "create", "reconciliation_item_id": item["id"], "interface_id": interface_id, "expected_connection_id": None,
                                           "port_id": port_id, "cable_id": data.cable_id, "reason": reason}, user["id"])
    return {**result, "changes": [created["change_id"]], "connection_id": created["connection_id"]}


# Sorumlunun kabul veya ret kararını sürüm kontrolüyle uygular; kabul başarısız olursa hiçbir kayıt yarım değişmez.
@router.post("/items/{id}/decision")
def decide(id: int, data: DecisionInput, user=Depends(manager), db=Depends(database)):
    with transaction(db):
        item = get_record(db, "reconciliation_items", id)
        require(item["status"] == "open", "Bu kalem için karar zaten verilmiş.")
        require(item["version"] == data.version, "Kalem güncellendi. Güncel bilgileri açıp tekrar deneyin.")
        result = apply_accept(db, item, data, user) if data.decision == "accept" else {}
        status = "accepted" if data.decision == "accept" else "dismissed"
        db.execute("UPDATE reconciliation_items SET status=?,decided_by=?,decided_at=?,decision_reason=?,result_json=?,version=version+1 WHERE id=?",
                   (status, user["id"], now(), data.reason, json.dumps(result), id))
        audit(db, "reconciliation_item", id, data.decision, {"status": "open", "kind": item["kind"]}, {"status": status, **result}, data.reason, user["id"])
    return {"status": status, **result}
