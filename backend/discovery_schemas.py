# Keşif ve mutabakat istek modelleri: collector gözlemleri, token ve uyuşmazlık kararları.
from datetime import datetime
from typing import Literal
from pydantic import Field, field_validator
from backend.schemas import Input


# Bir switch portunun çalışma anındaki link durumu; uplink işareti collector tarafından verilir.
class PortObservation(Input):
    number: int = Field(gt=0, le=1024)
    oper_status: Literal["up", "down", "unknown"]
    uplink: bool = False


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
