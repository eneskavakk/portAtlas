# PortAtlas collector: yönetilebilir switch'lerden salt-okunur SNMPv3 verisi okur ve PortAtlas'a gözlem olarak gönderir.
# Uç cihazlara (PLC, HMI, robot) hiçbir paket göndermez; yalnızca yapılandırmadaki switch yönetim adresleriyle konuşur.
# Tek yazma işlemi set_port_admin'dir: sunucu tarafından, ayrı yazma kullanıcısıyla ve yalnızca ifAdminStatus için çağrılır.
"""Kullanım:
    python -m collector.portatlas_collector --config collector.json            # tüm switch'leri bir kez oku ve gönder
    python -m collector.portatlas_collector --config collector.json --dry-run  # göndermeden anlık görüntüyü yazdır
    python -m collector.portatlas_collector --server URL --from-file snapshot.json

Token, PORTATLAS_COLLECTOR_TOKEN ortam değişkeninden okunur; komut satırına veya yapılandırma dosyasına yazılmaz.
"""
import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
import platform
import re
import ssl
import sys
import threading
import urllib.error
import urllib.request

# Okunan MIB nesneleri. Tamamı standart ve salt-okunurdur; collector komutu SET işlemi yapmaz.
OIDS = {
    "if_oper_status": "1.3.6.1.2.1.2.2.1.8",          # IF-MIB::ifOperStatus (1 up, 2 down)
    "if_name": "1.3.6.1.2.1.31.1.1.1.1",              # IF-MIB::ifName
    "base_port_if_index": "1.3.6.1.2.1.17.1.4.1.2",   # BRIDGE-MIB::dot1dBasePortIfIndex
    "q_fdb_port": "1.3.6.1.2.1.17.7.1.2.2.1.2",       # Q-BRIDGE-MIB::dot1qTpFdbPort (VLAN'lı MAC tablosu)
    "q_fdb_status": "1.3.6.1.2.1.17.7.1.2.2.1.3",     # Q-BRIDGE-MIB::dot1qTpFdbStatus (3 learned)
    "fdb_port": "1.3.6.1.2.1.17.4.3.1.2",             # BRIDGE-MIB::dot1dTpFdbPort (VLAN'sız yedek)
    "fdb_status": "1.3.6.1.2.1.17.4.3.1.3",           # BRIDGE-MIB::dot1dTpFdbStatus (3 learned)
    "arp": "1.3.6.1.2.1.4.22.1.2",                    # IP-MIB::ipNetToMediaPhysAddress
    "lldp_name": "1.0.8802.1.1.2.1.4.1.1.9",          # LLDP-MIB::lldpRemSysName
}
# İsteğe bağlı sütunlar. Anahtarlar ifIndex ile eşleşir, panel numarasıyla değil.
HEALTH_OIDS = {
    "in_errors": "1.3.6.1.2.1.2.2.1.14",
    "out_errors": "1.3.6.1.2.1.2.2.1.20",
    "in_discards": "1.3.6.1.2.1.2.2.1.13",
    "out_discards": "1.3.6.1.2.1.2.2.1.19",
    "fcs": "1.3.6.1.2.1.10.7.2.1.3",
    "alignment": "1.3.6.1.2.1.10.7.2.1.2",
    "discontinuity": "1.3.6.1.2.1.31.1.1.1.19",
    "speed_mbps": "1.3.6.1.2.1.31.1.1.1.15",
    "rx_unicast": "1.3.6.1.2.1.31.1.1.1.7",
    "rx_multicast": "1.3.6.1.2.1.31.1.1.1.8",
    "rx_broadcast": "1.3.6.1.2.1.31.1.1.1.9",
    # Trafik hızı ve DoS tespiti için IF-MIB 64 bit bayt ve giden paket sayaçları.
    "rx_octets": "1.3.6.1.2.1.31.1.1.1.6",
    "tx_octets": "1.3.6.1.2.1.31.1.1.1.10",
    "tx_unicast": "1.3.6.1.2.1.31.1.1.1.11",
    "tx_multicast": "1.3.6.1.2.1.31.1.1.1.12",
    "tx_broadcast": "1.3.6.1.2.1.31.1.1.1.13",
    "uptime": "1.3.6.1.2.1.1.3",
}
OIDS.update(HEALTH_OIDS)
LEARNED = 3
IF_ADMIN_STATUS = "1.3.6.1.2.1.2.2.1.7"               # IF-MIB::ifAdminStatus (1 up, 2 down); port açma/kapatmada yazılır
ADMIN_STATES = {1: "up", 2: "down", 3: "testing"}
OPER_STATES = {1: "up", 2: "down"}
AUTH = {"SHA": "usmHMACSHAAuthProtocol", "SHA256": "usmHMAC192SHA256AuthProtocol", "SHA512": "usmHMAC384SHA512AuthProtocol"}
PRIV = {"AES128": "usmAesCfb128Protocol", "AES256": "usmAesCfb256Protocol"}


# OID'in kök sonrası kısmını tamsayı listesi olarak döndürür; kök eşleşmiyorsa None.
def suffix(oid, root):
    oid, root = str(oid).lstrip("."), root.lstrip(".")
    if not oid.startswith(root + "."):
        return None
    return [int(x) for x in oid[len(root) + 1:].split(".")]


# MAC baytlarını (OctetString) veya metni AA:BB:CC:DD:EE:FF biçimine çevirir.
def mac_text(value):
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value).hex()
    else:
        raw = re.sub(r"[^0-9A-Fa-f]", "", str(value))
    return ":".join(raw[i:i + 2] for i in range(0, 12, 2)).upper() if len(raw) == 12 else None


# Bridge port numarasını ön panel port numarasına çevirir: varsayılan bridge port; "if_name" ifName'deki son sayıyı kullanır.
def port_number(base_port, if_index, if_names, mode, port_map, ignore_prefixes=()):
    # Ön panelde olmayan dahili portlar (ör. IE3300 AppGigabitEthernet "Ap1/1") gözlem dışı bırakılır.
    if ignore_prefixes and if_names.get(if_index, "").startswith(tuple(ignore_prefixes)):
        return None
    if str(base_port) in port_map:
        return int(port_map[str(base_port)])
    if mode == "if_name":
        match = re.search(r"(\d+)\D*$", if_names.get(if_index, ""))
        return int(match.group(1)) if match else None
    return base_port


# Ön panel port numarasını ifIndex'e çevirir; taramadaki eşlemeyle aynı kuralı kullanır, belirsiz eşlemede None döner.
def if_index_for_port(switch, walks, number):
    mode, port_map = switch.get("port_mode", "bridge_port"), switch.get("port_map", {})
    names = {s[0]: str(v) for oid, v in walks.get("if_name", []) if (s := suffix(oid, OIDS["if_name"]))}
    base_to_if = {s[0]: int(v) for oid, v in walks.get("base_port_if_index", []) if (s := suffix(oid, OIDS["base_port_if_index"]))}
    ignore = switch.get("ignore_if_prefixes", [])
    found = {i for b, i in base_to_if.items() if port_number(b, i, names, mode, port_map, ignore) == number}
    return found.pop() if len(found) == 1 else None


# SNMP yürüyüş sonuçlarından PortAtlas anlık görüntüsü üretir. Ağ erişimi yoktur; testler bu fonksiyonu doğrudan besler.
def build_snapshot(switch, walks, collected_at=None):
    mode, port_map = switch.get("port_mode", "bridge_port"), switch.get("port_map", {})
    uplinks = set(switch.get("uplink_ports", []))
    status = {s[0]: int(v) for oid, v in walks.get("if_oper_status", []) if (s := suffix(oid, OIDS["if_oper_status"]))}
    names = {s[0]: str(v) for oid, v in walks.get("if_name", []) if (s := suffix(oid, OIDS["if_name"]))}
    base_to_if = {s[0]: int(v) for oid, v in walks.get("base_port_if_index", []) if (s := suffix(oid, OIDS["base_port_if_index"]))}
    ignore = switch.get("ignore_if_prefixes", [])
    base_to_port = {b: port_number(b, i, names, mode, port_map, ignore) for b, i in base_to_if.items()}
    metrics = {}
    for key, root in HEALTH_OIDS.items():
        for oid, value in walks.get(key, []):
            index = suffix(oid, root)
            if index and len(index) == 1 and isinstance(value, int) and value >= 0:
                metrics.setdefault(index[0], {})[key] = value
    ports = []
    for base, number in sorted(base_to_port.items()):
        if number is None:
            continue
        code = status.get(base_to_if[base])
        ports.append({"number": number, "oper_status": "up" if code == 1 else "down" if code == 2 else "unknown", "uplink": number in uplinks})
        index = base_to_if[base]
        if index in metrics:
            ports[-1]["counters"] = {**metrics.get(0, {}), **metrics[index], "if_index": index}
    # Q-BRIDGE tablosu varsa o kullanılır; son altı alt-tanımlayıcı MAC adresidir, öncesi VLAN/FDB kimliğidir.
    fdb_key, status_key = ("q_fdb_port", "q_fdb_status") if walks.get("q_fdb_port") else ("fdb_port", "fdb_status")
    learned = {tuple(s[-6:]): int(v) for oid, v in walks.get(status_key, []) if (s := suffix(oid, OIDS[status_key]))}
    arp = {}
    for oid, v in walks.get("arp", []):
        s = suffix(oid, OIDS["arp"])
        if s and len(s) >= 5 and (mac := mac_text(v)):
            arp[mac] = ".".join(map(str, s[-4:]))
    lldp = {}
    for oid, v in walks.get("lldp_name", []):
        s = suffix(oid, OIDS["lldp_name"])
        # lldpRemTable indeksi: zaman damgası, yerel port numarası, komşu indeksi. Yerel port bridge port kabul edilir.
        if s and len(s) >= 3 and str(v).strip():
            lldp.setdefault(base_to_port.get(s[1], s[1]), str(v).strip())
    for port in ports:
        if port["number"] in lldp:
            port["neighbor"] = lldp[port["number"]][:255]
    endpoints, seen = [], set()
    for oid, v in walks.get(fdb_key, []):
        s = suffix(oid, OIDS[fdb_key])
        if not s or len(s) < 6:
            continue
        mac_bytes = tuple(s[-6:])
        # Yalnızca öğrenilmiş girdiler; switch'in kendi MAC'i (self) ve statik girdiler gözlem değildir.
        if learned and learned.get(mac_bytes) != LEARNED:
            continue
        number = base_to_port.get(int(v))
        mac = ":".join(f"{b:02X}" for b in mac_bytes)
        if number is None or (number, mac) in seen:
            continue
        seen.add((number, mac))
        endpoints.append({"port": number, "mac": mac, "ip": arp.get(mac, ""), "lldp_name": ""})
    # LLDP adı, portta tek MAC varsa o uca eklenir; birden çok MAC'te hangisine ait olduğu bilinemez.
    for number, name in lldp.items():
        on_port = [e for e in endpoints if e["port"] == number]
        if len(on_port) == 1:
            on_port[0]["lldp_name"] = name[:255]
    return {"switch_asset_code": switch["asset_code"], "source": "snmp",
            "collected_at": (collected_at or datetime.now(timezone.utc)).isoformat(), "ports": ports, "endpoints": endpoints}


# pysnmp değerini sade Python türüne çevirir: ARP MAC'i bayt, sayısal tablolar tamsayı, diğerleri metin.
def snmp_value(name, value):
    if name == "arp":
        return bytes(value.asOctets())
    try:
        return int(value)
    except (TypeError, ValueError):
        return str(value)


_engine_lock = threading.Lock()


# Yerel SNMP motorunun başlatılamamasını switch erişim hatalarından ayırır.
class EngineStartError(RuntimeError):
    pass


# pysnmp 7.1.34 motor kimliğinde bilgisayar adının ilk 16 karakterini tek bayt sayar.
def create_snmp_engine(hl):
    with _engine_lock:
        original = platform.node
        name = original()
        if all(ord(char) < 256 for char in name[:16]):
            return hl.SnmpEngine()

        # UTF-8 baytlarını yalnızca motoru kuran iş parçacığına ve yalnızca kurulum süresince sunar.
        owner = threading.get_ident()
        encoded = name.encode("utf-8").decode("latin-1")

        # Diğer iş parçacıklarının bilgisayar adını normal biçimde okumasını sağlar.
        def engine_node():
            return encoded if threading.get_ident() == owner else original()

        try:
            platform.node = engine_node
            return hl.SnmpEngine()
        finally:
            platform.node = original


# Tek switch'i SNMPv3 authPriv ile okur. pysnmp yalnızca bu fonksiyonda gerekir; v1/v2c bilinçli olarak desteklenmez.
async def walk_switch(switch, auth_key=None, priv_key=None):
    try:
        from pysnmp.hlapi.v3arch import asyncio as hl
    except ImportError:
        raise EngineStartError("SNMP için 'pip install -r requirements-collector.txt' çalıştırın.") from None
    snmp = switch["snmp"]
    if auth_key is None:
        auth_key = os.getenv(snmp.get("auth_key_env", ""), "")
    if priv_key is None:
        priv_key = os.getenv(snmp.get("priv_key_env", ""), "")
    if len(auth_key) < 8 or len(priv_key) < 8:
        raise RuntimeError(f"{switch['asset_code']}: SNMPv3 anahtarları {snmp.get('auth_key_env', '')} / {snmp.get('priv_key_env', '')} ortam değişkenlerinde bulunamadı.")
    user = hl.UsmUserData(snmp["user"], auth_key, priv_key,
                          authProtocol=getattr(hl, AUTH[snmp.get("auth_protocol", "SHA256")]),
                          privProtocol=getattr(hl, PRIV[snmp.get("priv_protocol", "AES128")]))
    try:
        engine = create_snmp_engine(hl)
    except Exception:
        raise EngineStartError("Sunucuda SNMP motoru başlatılamadı. Kurulu SNMP paketlerini kontrol edin.") from None
    # Kısa zaman aşımı, tek yeniden deneme ve küçük toplu okuma: switch'in yönetim CPU'su yorulmaz.
    walks = {}
    try:
        target = await hl.UdpTransportTarget.create((switch["host"], int(switch.get("port", 161))), timeout=3, retries=1)
        for name, oid in OIDS.items():
            if name == "arp" and not switch.get("read_arp", True):
                continue
            result = []
            async for error, status, _, binds in hl.bulk_walk_cmd(engine, user, target, hl.ContextData(), 0, 10,
                                                                  hl.ObjectType(hl.ObjectIdentity(oid)), lexicographicMode=False, lookupMib=False):
                # Switch hiç yanıt vermiyorsa boş görüntü gönderilmez: boş görüntü açık uyuşmazlıkları yanlışlıkla "görülmüyor" yapardı.
                if error and name == "if_oper_status":
                    raise OSError(f"SNMP yanıtı alınamadı: {error}")
                if error or status:
                    # Desteklenmeyen tablo (ör. Q-BRIDGE yok) yürüyüşü durdurur; diğer tablolar okunmaya devam eder.
                    break
                result += [(str(oid), snmp_value(name, value)) for oid, value in binds]
            walks[name] = result
    finally:
        engine.close_dispatcher()
    if not walks.get("if_oper_status") or not walks.get("base_port_if_index"):
        raise OSError("Port durumu veya bridge port tablosu okunamadı; görüntü gönderilmedi.")
    return walks


# Ön panel portunu SNMPv3 SET ile yönetimsel olarak açar (enable=True) veya kapatır, ardından durumu tekrar okur.
# Uplink ve yetki denetimi çağıran sunucudadır; burada yalnızca tek ifAdminStatus nesnesi yazılır.
async def set_port_admin(switch, number, enable, auth_key, priv_key):
    try:
        from pysnmp.hlapi.v3arch import asyncio as hl
    except ImportError:
        raise EngineStartError("SNMP için 'pip install -r requirements-collector.txt' çalıştırın.") from None
    snmp = switch["snmp"]
    user = hl.UsmUserData(snmp["user"], auth_key, priv_key,
                          authProtocol=getattr(hl, AUTH[snmp.get("auth_protocol", "SHA256")]),
                          privProtocol=getattr(hl, PRIV[snmp.get("priv_protocol", "AES128")]))
    try:
        engine = create_snmp_engine(hl)
    except Exception:
        raise EngineStartError("Sunucuda SNMP motoru başlatılamadı. Kurulu SNMP paketlerini kontrol edin.") from None
    try:
        target = await hl.UdpTransportTarget.create((switch["host"], int(switch.get("port", 161))), timeout=3, retries=1)
        walks = {}
        for name in ("if_name", "base_port_if_index"):
            result = []
            async for error, status, _, binds in hl.bulk_walk_cmd(engine, user, target, hl.ContextData(), 0, 10,
                                                                  hl.ObjectType(hl.ObjectIdentity(OIDS[name])), lexicographicMode=False, lookupMib=False):
                if error:
                    raise OSError(f"SNMP yanıtı alınamadı: {error}")
                if status:
                    break
                result += [(str(oid), snmp_value(name, value)) for oid, value in binds]
            walks[name] = result
        if_index = if_index_for_port(switch, walks, number)
        if if_index is None:
            raise LookupError(f"Port {number} switch arayüzleriyle eşleştirilemedi.")
        error, status, _, _ = await hl.set_cmd(engine, user, target, hl.ContextData(),
                                               hl.ObjectType(hl.ObjectIdentity(f"{IF_ADMIN_STATUS}.{if_index}"), hl.Integer32(1 if enable else 2)),
                                               lookupMib=False)
        if error:
            raise OSError(f"SNMP yanıtı alınamadı: {error}")
        if status:
            # noAccess/notWritable/authorizationError: kullanıcının yazma görünümü bu nesneyi kapsamıyor.
            raise PermissionError(f"Switch yazma isteğini reddetti: {status.prettyPrint()}")
        error, status, _, binds = await hl.get_cmd(engine, user, target, hl.ContextData(),
                                                   hl.ObjectType(hl.ObjectIdentity(f"{IF_ADMIN_STATUS}.{if_index}")),
                                                   hl.ObjectType(hl.ObjectIdentity(f"{OIDS['if_oper_status']}.{if_index}")), lookupMib=False)
        admin = oper = None
        if not error and not status:
            values = [snmp_value("", value) for _, value in binds]
            admin, oper = (v if isinstance(v, int) else None for v in values)
    finally:
        engine.close_dispatcher()
    return {"if_index": if_index, "admin_status": ADMIN_STATES.get(admin, "unknown"), "oper_status": OPER_STATES.get(oper, "unknown")}


# Anlık görüntüyü Bearer token ile PortAtlas'a gönderir; sunucunun JSON yanıtını döndürür.
def send(server, token, snapshot, ca_file=None):
    request = urllib.request.Request(server.rstrip("/") + "/api/discovery/runs", data=json.dumps(snapshot).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"}, method="POST")
    # Sertifika doğrulaması kapatılamaz; kurum içi CA kullanılıyorsa dosyası verilir.
    context = ssl.create_default_context(cafile=ca_file) if ca_file else None
    try:
        with urllib.request.urlopen(request, timeout=30, context=context) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:500]
        raise SystemExit(f"PortAtlas isteği reddetti ({error.code}): {detail}")


# JSON dosyasını UTF-8 olarak okur ve dosyayı kapatır.
def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# Komut satırını okur; her switch sırayla okunur, biri başarısız olsa da diğerleri gönderilir.
def main(argv=None):
    parser = argparse.ArgumentParser(description="PortAtlas switch collector (salt-okunur SNMPv3)")
    parser.add_argument("--config", help="Collector yapılandırma JSON dosyası")
    parser.add_argument("--server", help="PortAtlas adresi (yapılandırmadakini geçersiz kılar)")
    parser.add_argument("--from-file", help="SNMP yerine hazır anlık görüntü JSON dosyası gönder")
    parser.add_argument("--dry-run", action="store_true", help="Göndermeden anlık görüntüyü yazdır")
    parser.add_argument("--ca-file", help="Kurum içi sertifika otoritesi dosyası (PEM)")
    args = parser.parse_args(argv)
    config = read_json(args.config) if args.config else {}
    server = args.server or config.get("server")
    token = os.environ.get("PORTATLAS_COLLECTOR_TOKEN", "")
    if not args.dry_run and (not server or not token):
        raise SystemExit("PortAtlas adresi (--server veya yapılandırma) ve PORTATLAS_COLLECTOR_TOKEN gerekli.")
    if args.from_file:
        # Dosya bir şablondur; gözlem zamanı gönderim anı olarak yazılır, dosyadaki eski tarih kullanılmaz.
        snapshots = [read_json(args.from_file) | {"source": "file", "collected_at": datetime.now(timezone.utc).isoformat()}]
    else:
        snapshots = []
        for switch in config.get("switches", []):
            try:
                snapshots.append(build_snapshot(switch, asyncio.run(walk_switch(switch))))
            except RuntimeError as error:
                raise SystemExit(str(error)) from None
            except (OSError, TimeoutError) as error:
                print(f"{switch['asset_code']}: okunamadı ({error})", file=sys.stderr)
    failed = False
    for snapshot in snapshots:
        if args.dry_run:
            print(json.dumps(snapshot, ensure_ascii=False, indent=2))
            continue
        try:
            result = send(server, token, snapshot, args.ca_file or config.get("ca_file"))
            print(f"{snapshot['switch_asset_code']}: çalışma #{result['run_id']}, yeni {result['opened']}, güncellenen {result['updated']}, artık görülmeyen {result['cleared']}")
        except SystemExit as error:
            failed = True
            print(f"{snapshot['switch_asset_code']}: {error}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
