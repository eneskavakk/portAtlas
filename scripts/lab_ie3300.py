# Laboratuvar kurulumu için önce bir yönetici oluşturun, sonra python -m scripts.lab_ie3300 çalıştırın.
import json
import os
import secrets
from pathlib import Path
from backend.db.database import ROOT, initialize, closing_connection, transaction, now
from backend.security import token_hash
from backend.discovery_schemas import TargetInput
from backend.services.scan_targets import save_target

ASSET, PORTS = "PA-IE3300-01", 10


def add_profile(db, manager_id, *, example_only=False):
    """Demo gerçek yerel ayarları okumaz. Mevcut hedefi ve anahtarlarını korur."""
    config_path = ROOT / "lab/collector.ie3300.json"
    is_example = example_only or not config_path.exists()
    if is_example:
        config_path = ROOT / "lab/collector.ie3300.example.json"
    address_label = "Örnek adres (doğrulanmadı)" if is_example else "Yönetim"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    switch = next(item for item in config["switches"] if item["asset_code"] == ASSET)
    snmp = switch["snmp"]
    if not db.execute("SELECT 1 FROM devices WHERE asset_code=?", (ASSET,)).fetchone():
        loc = db.execute("SELECT id FROM locations WHERE code='LAB-01'").fetchone()
        if loc is None:
            loc_id = db.execute("INSERT INTO locations(code,name,kind) VALUES ('LAB-01','Laboratuvar','facility')").lastrowid
        else:
            loc_id = loc["id"]
        dev = db.execute("INSERT INTO devices(asset_code,name,device_type,location_id,brand,model,description,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                         (ASSET, "Laboratuvar IE3300 Switch", "switch", loc_id, "Cisco", "IE-3300-8U2X",
                          f"{address_label} {switch['host']} · Te1/1, Te1/2, Gi1/3–Gi1/10", now(), now())).lastrowid
        db.executemany("INSERT INTO switch_ports(device_id,number) VALUES (?,?)", [(dev, n) for n in range(1, PORTS + 1)])
        print(f"{ASSET} switch kaydı {PORTS} portla eklendi.")
    else:
        print(f"{ASSET} zaten kayıtlı.")
    dev = db.execute("SELECT id FROM devices WHERE asset_code=?", (ASSET,)).fetchone()["id"]
    if not db.execute("SELECT 1 FROM scan_targets WHERE switch_id=?", (dev,)).fetchone():
        target = TargetInput(host=switch["host"], snmp_port=switch.get("port", 161), snmp_user=snmp["user"],
                             auth_protocol=snmp["auth_protocol"], priv_protocol=snmp["priv_protocol"],
                             port_mode=switch["port_mode"], port_map=switch["port_map"], read_arp=switch["read_arp"],
                             ignore_if_prefixes=switch["ignore_if_prefixes"], uplink_ports=switch["uplink_ports"])
        save_target(db, dev, target, manager_id)
        print("Tarama hedefi kapalı ve anahtarsız eklendi.")


# Mevcut switch ve tarama ayarlarına dokunmadan eksik laboratuvar kayıtlarını ekler.
def main():
    path = Path(os.getenv("PORTATLAS_DB", str(ROOT / "data/portatlas.db")))
    initialize(path)
    out = ROOT / "lab/collector-token.txt"
    with closing_connection(path) as db, transaction(db):
        manager = db.execute("SELECT id FROM users WHERE role='manager' AND active=1 ORDER BY id LIMIT 1").fetchone()
        if manager is None:
            raise SystemExit("Aktif IT/OT sorumlusu yok; önce 'python -m scripts.manage create-admin' çalıştırın.")
        add_profile(db, manager["id"])
        # Farklı veritabanları aynı laboratuvar token dosyasının üzerine yazmamalı.
        if out.exists():
            return
        token = "pa_col_" + secrets.token_urlsafe(32)
        db.execute("INSERT INTO collector_tokens(name,token_hash,created_by,created_at) VALUES (?,?,?,?)",
                   (f"Lab collector {ASSET}", token_hash(token), manager["id"], now()))
    with out.open("x", encoding="utf-8") as file:
        file.write(token)
    print(f"Collector token'ı oluşturuldu ve {out.relative_to(ROOT)} dosyasına yazıldı.")


if __name__ == "__main__":
    main()
