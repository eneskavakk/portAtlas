-- Collector kimlikleri: düz metin token saklanmaz, yalnızca SHA-256 özeti tutulur; iptal edilen token geri gelmez.
CREATE TABLE collector_tokens (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
 created_by INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL,
 last_used_at TEXT, revoked_at TEXT, revoked_by INTEGER REFERENCES users(id)
);
-- Bir switch'ten alınan tek anlık görüntü; gözlemler bu çalışmaya bağlanır ve yetkili kayıtlardan ayrı kalır.
CREATE TABLE discovery_runs (
 id INTEGER PRIMARY KEY, token_id INTEGER NOT NULL REFERENCES collector_tokens(id),
 switch_id INTEGER NOT NULL REFERENCES devices(id),
 source TEXT NOT NULL CHECK(source IN ('snmp','file')),
 collected_at TEXT NOT NULL, received_at TEXT NOT NULL,
 port_count INTEGER NOT NULL DEFAULT 0, endpoint_count INTEGER NOT NULL DEFAULT 0
);
-- Çalışmadaki port bağlantı durumu; uplink işareti tanımsız cihaz kontrolünü bu port için kapatır.
CREATE TABLE port_observations (
 id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES discovery_runs(id),
 port_number INTEGER NOT NULL CHECK(port_number>0),
 oper_status TEXT NOT NULL CHECK(oper_status IN ('up','down','unknown')),
 uplink INTEGER NOT NULL DEFAULT 0 CHECK(uplink IN (0,1)),
 UNIQUE(run_id,port_number)
);
-- Bir portta görülen MAC adresi ve varsa ARP/LLDP bilgisi; aynı portta birden çok satır olabilir.
CREATE TABLE endpoint_observations (
 id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES discovery_runs(id),
 port_number INTEGER NOT NULL CHECK(port_number>0), mac TEXT NOT NULL,
 ip TEXT NOT NULL DEFAULT '', lldp_name TEXT NOT NULL DEFAULT '',
 UNIQUE(run_id,port_number,mac)
);
-- Kayıtlı arayüzün en son nerede ve hangi IP ile görüldüğü; network_interfaces satırını değiştirmez.
CREATE TABLE interface_sightings (
 interface_id INTEGER PRIMARY KEY REFERENCES network_interfaces(id),
 run_id INTEGER NOT NULL REFERENCES discovery_runs(id), switch_id INTEGER NOT NULL REFERENCES devices(id),
 port_number INTEGER NOT NULL, ip TEXT NOT NULL DEFAULT '', seen_at TEXT NOT NULL
);
-- Kayıt ile gözlem arasındaki fark; yalnızca sorumlu kararıyla kapanır, koşul kalksa da kendiliğinden silinmez.
CREATE TABLE reconciliation_items (
 id INTEGER PRIMARY KEY,
 kind TEXT NOT NULL CHECK(kind IN ('moved','unrecorded','unknown_device','link_down')),
 status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','accepted','dismissed')),
 switch_id INTEGER NOT NULL REFERENCES devices(id), port_number INTEGER NOT NULL,
 mac TEXT NOT NULL DEFAULT '', ip TEXT NOT NULL DEFAULT '', lldp_name TEXT NOT NULL DEFAULT '',
 interface_id INTEGER REFERENCES network_interfaces(id), connection_id INTEGER REFERENCES connections(id),
 still_present INTEGER NOT NULL DEFAULT 1 CHECK(still_present IN (0,1)),
 first_run_id INTEGER NOT NULL REFERENCES discovery_runs(id), last_run_id INTEGER NOT NULL REFERENCES discovery_runs(id),
 first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
 decided_by INTEGER REFERENCES users(id), decided_at TEXT, decision_reason TEXT NOT NULL DEFAULT '',
 result_json TEXT, version INTEGER NOT NULL DEFAULT 1,
 CHECK((status='open') = (decided_at IS NULL))
);
-- Aynı tür, switch, port ve MAC için ikinci açık kalem açılmaz; tekrar eden taramalar mevcut kalemi günceller.
CREATE UNIQUE INDEX uq_open_reconciliation ON reconciliation_items(kind,switch_id,port_number,mac) WHERE status='open';
-- Kuyruk ekranı durum ve switch'e göre okunur.
CREATE INDEX ix_reconciliation_status ON reconciliation_items(status,switch_id);
-- Switch başına son çalışmayı bulmak için.
CREATE INDEX ix_discovery_runs_switch ON discovery_runs(switch_id,id);
-- MAC ile kayıtlı arayüz eşleştirmesi her çalışmada yapılır.
CREATE INDEX ix_interfaces_mac ON network_interfaces(mac);
