"""Gerçek ağa çıkmadan, yalnızca yeni bir dosyada iki switch ve altı örnek tarama hazırla."""
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets

from backend.db.database import closing_connection, now, transaction
from backend.discovery_schemas import RunInput
from backend.security import token_hash
from backend.services.discovery import ingest_run
from scripts.manage import seed_demo
from scripts.seed_ot import seed_ot


def seed_network(path):
    if path.exists():
        raise SystemExit("Demo için yeni bir veritabanı yolu seçin.")
    seed_demo(path)
    seed_ot(path)
    with closing_connection(path) as db, transaction(db):
        stamp = now()
        token = db.execute("""INSERT INTO collector_tokens(name,token_hash,created_by,created_at,revoked_at,revoked_by)
            VALUES ('Ağ demosu',?,1,?,?,1)""", (token_hash(secrets.token_urlsafe()), stamp, stamp)).lastrowid
        for i, fcs in enumerate([120, 120, 123, 148, 187, 326]):
            collected = datetime.now(timezone.utc) - timedelta(minutes=15 * (5-i))
            for code, count, hosts in [("SW-HAT2-01", 24, {3: 2, 5: 1, 16: 7}), ("SW-HAT3-01", 16, {1: 3, 2: 4})]:
                ports, endpoints = [], []
                for number in range(1, count+1):
                    device = hosts.get(number)
                    active = bool(device or number in (9, count-1))
                    errors = fcs if device == 1 else 0
                    port = dict(number=number, oper_status="up" if active else "down", uplink=number == count-1,
                                counters=dict(fcs=errors, alignment=0, in_errors=errors, out_errors=0,
                                              in_discards=0, out_discards=i*12 if device == 4 else 0,
                                              rx_unicast=i*45000 if active else 0, rx_multicast=0, rx_broadcast=0,
                                              speed_mbps=1000 if active else 0, uptime=50000+i*90000))
                    if port["uplink"]:
                        port["neighbor"] = "CORE-LAB"
                    if device:
                        endpoints.append(dict(port=number, mac=f"00:1B:44:11:3A:{device:02X}", ip=f"192.168.20.{40+device}"))
                    ports.append(port)
                if count == 24:
                    endpoints.append(dict(port=9, mac="AA:BB:CC:01:02:03", lldp_name="Test-PC"))
                ingest_run(db, token, RunInput(switch_asset_code=code, collected_at=collected, source="file",
                                             ports=ports, endpoints=endpoints))
    print("Ağ demosu hazır. SW-HAT2-01 / Port 05 için hata artışı örneği eklendi.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    seed_network(parser.parse_args().db)
