# Keşif ve mutabakat istek modelleri: collector gözlemleri, token ve uyuşmazlık kararları.
from datetime import datetime
from typing import Annotated, Literal
from ipaddress import IPv4Address
import re
from pydantic import Field, SecretStr, field_validator, model_validator
from backend.schemas import Input


# Yalnızca tek switch yönetim adresini ve SNMPv3 authPriv ayarlarını kabul eder.
class TargetInput(Input):
    host: str = Field(min_length=1, max_length=253)
    snmp_port: int = Field(default=161, ge=1, le=65535)
    snmp_user: str = Field(min_length=1, max_length=32)
    auth_protocol: Literal["SHA", "SHA256", "SHA512"] = "SHA256"
    priv_protocol: Literal["AES128", "AES256"] = "AES128"
    auth_key: SecretStr = SecretStr("")
    priv_key: SecretStr = SecretStr("")
    port_mode: Literal["bridge_port", "if_name"] = "bridge_port"
    port_map: dict[Annotated[str, Field(pattern=r"^[1-9][0-9]{0,8}$")], Annotated[int, Field(gt=0, strict=True)]] = Field(default_factory=dict, max_length=1024)
    ignore_if_prefixes: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(default_factory=list, max_length=64)
    uplink_ports: list[Annotated[int, Field(gt=0, strict=True)]] = Field(default_factory=list, max_length=1024)
    read_arp: bool = True
    interval_minutes: int = Field(default=15, ge=1, le=1440)
    enabled: bool = False
    # Port açma/kapatma için okuma kullanıcısından ayrı SNMPv3 yazma kullanıcısı; boş anahtar önceki değeri korur.
    port_control: bool = False
    write_user: str = Field(default="", max_length=32)
    write_auth_key: SecretStr = SecretStr("")
    write_priv_key: SecretStr = SecretStr("")
    version: int | None = Field(default=None, ge=1)

    # IPv4 veya DNS adı bekler, adres aralıklarını ve çoklu yayın adreslerini reddeder.
    @field_validator("host")
    @classmethod
    def single_host(cls, value):
        if re.fullmatch(r"[0-9.]+", value):
            try:
                ip = IPv4Address(value)
                if not (ip.is_multicast or ip.is_unspecified or int(ip) == 0xffffffff):
                    return value
            except ValueError:
                pass
        elif all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label) for label in value.split(".")):
            return value
        raise ValueError("Tek bir switch yönetim adresi girin.")

    # Boş anahtar önceki değeri korur, yeni anahtarın çevresindeki boşluklar da değere dahildir.
    @field_validator("auth_key", "priv_key", "write_auth_key", "write_priv_key")
    @classmethod
    def key_length(cls, key):
        if key and len(key) < 8:
            raise ValueError("SNMP anahtarı en az 8 karakter olmalıdır.")
        return key


# Port açma/kapatma isteği: hedef durum ve zorunlu gerekçe.
class PortAdminInput(Input):
    enabled: bool
    reason: str = Field(min_length=3, max_length=2000)


Counter = Annotated[int, Field(strict=True, ge=0, le=2**32 - 1)]
HighCounter = Annotated[int, Field(strict=True, ge=0, le=2**64 - 1)]


class PortCounters(Input):
    if_index: Counter | None = None
    uptime: Counter | None = None
    discontinuity: Counter | None = None
    fcs: Counter | None = None
    alignment: Counter | None = None
    in_errors: Counter | None = None
    out_errors: Counter | None = None
    in_discards: Counter | None = None
    out_discards: Counter | None = None
    speed_mbps: Counter | None = None
    rx_unicast: HighCounter | None = None
    rx_multicast: HighCounter | None = None
    rx_broadcast: HighCounter | None = None
    rx_octets: HighCounter | None = None
    tx_octets: HighCounter | None = None
    tx_unicast: HighCounter | None = None
    tx_multicast: HighCounter | None = None
    tx_broadcast: HighCounter | None = None


class VlanMembership(Input):
    id: int = Field(strict=True, ge=1, le=4094)
    name: str = Field(default="", max_length=64)
    tagged: bool = Field(strict=True)


class PortVlan(Input):
    mode: Literal["access", "trunk"]
    members: list[VlanMembership] = Field(min_length=1, max_length=4094)

    @model_validator(mode="after")
    def validate_members(self):
        if len({v.id for v in self.members}) != len(self.members):
            raise ValueError("Aynı VLAN bir portta yalnızca bir kez tanımlanabilir.")
        if self.mode == "access" and (len(self.members) != 1 or self.members[0].tagged):
            raise ValueError("Access portu tek bir etiketsiz VLAN taşımalıdır.")
        if sum(not v.tagged for v in self.members) > 1:
            raise ValueError("Bir portta en fazla bir etiketsiz VLAN olabilir.")
        return self


# Bir switch portunun çalışma anındaki link durumu; uplink işareti collector tarafından verilir.
class PortObservation(Input):
    number: int = Field(gt=0, le=1024)
    oper_status: Literal["up", "down", "unknown"]
    uplink: bool = False
    counters: PortCounters | None = None
    vlan: PortVlan | None = None
    neighbor: str = Field(default="", max_length=255)


# Bir portta görülen MAC adresi; IP ARP tablosundan, ad LLDP komşusundan gelebilir.
class EndpointObservation(Input):
    port: int = Field(gt=0, le=1024)
    mac: str = Field(min_length=12, max_length=17)
    ip: str = Field(default="", max_length=45)
    lldp_name: str = Field(default="", max_length=255)


# Tek switch'in anlık görüntüsü; switch varlık koduyla eşleştirilir, IP adresiyle değil.
class RunInput(Input):
    switch_asset_code: str = Field(min_length=1, max_length=60)
    source: Literal["snmp", "file"]
    collected_at: datetime
    ports: list[PortObservation] = Field(default_factory=list, max_length=1024)
    endpoints: list[EndpointObservation] = Field(default_factory=list, max_length=8192)

    @field_validator("ports")
    @classmethod
    def consistent_vlans(cls, ports):
        names = {}
        for port in ports:
            if port.vlan:
                for member in port.vlan.members:
                    if member.name and names.setdefault(member.id, member.name) != member.name:
                        raise ValueError("Aynı taramada bir VLAN için farklı adlar girilemez.")
        return ports

    # Saat dilimi olmayan zaman, farklı collector saatleri arasında karşılaştırılamaz.
    @field_validator("collected_at")
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None:
            raise ValueError("Zaman damgası saat dilimi içermelidir.")
        return value


# Collector token'ına verilen ad; token değerini sunucu üretir.
class TokenInput(Input):
    name: str = Field(min_length=3, max_length=80)


# Tanımsız cihaz kabul edilirken açılacak yeni makine kaydının niyet alanları.
class NewDeviceInput(Input):
    asset_code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=160)
    location_id: int = Field(gt=0)
    brand: str = Field(default="", max_length=100)
    model: str = Field(default="", max_length=100)


# Uyuşmazlık kararı: kabul, türüne göre kablo veya cihaz bilgisi ister; ret yalnızca gerekçe ister.
class DecisionInput(Input):
    decision: Literal["accept", "dismiss"]
    reason: str = Field(min_length=3, max_length=2000)
    version: int = Field(ge=1)
    cable_id: int | None = Field(default=None, gt=0)
    device_id: int | None = Field(default=None, gt=0)
    new_device: NewDeviceInput | None = None
    interface_name: str = Field(default="Ethernet-1", min_length=1, max_length=60)
