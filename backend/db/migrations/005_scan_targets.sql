-- Eski token'lar bağımsız collector'a ait kalır. Uygulama için tek kimlik yeterlidir.
ALTER TABLE collector_tokens ADD COLUMN kind TEXT NOT NULL DEFAULT 'collector' CHECK(kind IN ('collector','internal'));
CREATE UNIQUE INDEX uq_internal_token ON collector_tokens(kind) WHERE kind='internal';

-- Tarama ayarları ve son çalışma bilgileri switch başına tek kayıtta tutulur.
CREATE TABLE scan_targets (
 id INTEGER PRIMARY KEY AUTOINCREMENT, switch_id INTEGER NOT NULL UNIQUE REFERENCES devices(id),
 host TEXT NOT NULL CHECK(length(trim(host)) BETWEEN 1 AND 253),
 snmp_port INTEGER NOT NULL DEFAULT 161 CHECK(snmp_port BETWEEN 1 AND 65535),
 snmp_user TEXT NOT NULL CHECK(length(trim(snmp_user)) BETWEEN 1 AND 32),
 auth_protocol TEXT NOT NULL DEFAULT 'SHA256' CHECK(auth_protocol IN ('SHA','SHA256','SHA512')),
 priv_protocol TEXT NOT NULL DEFAULT 'AES128' CHECK(priv_protocol IN ('AES128','AES256')),
 auth_key_enc TEXT, priv_key_enc TEXT,
 port_mode TEXT NOT NULL DEFAULT 'bridge_port' CHECK(port_mode IN ('bridge_port','if_name')),
 port_map_json TEXT NOT NULL DEFAULT '{}' CHECK(json_type(port_map_json)='object'),
 ignore_prefixes_json TEXT NOT NULL DEFAULT '[]' CHECK(json_type(ignore_prefixes_json)='array'),
 uplink_ports_json TEXT NOT NULL DEFAULT '[]' CHECK(json_type(uplink_ports_json)='array'),
 read_arp INTEGER NOT NULL DEFAULT 1 CHECK(read_arp IN (0,1)),
 interval_minutes INTEGER NOT NULL DEFAULT 15 CHECK(interval_minutes BETWEEN 1 AND 1440),
 enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
 last_attempt_at TEXT, last_success_at TEXT,
 last_status TEXT NOT NULL DEFAULT 'never' CHECK(last_status IN ('never','running','ok','error')),
 last_error TEXT, last_run_id INTEGER REFERENCES discovery_runs(id),
 created_by INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 CHECK(enabled=0 OR (coalesce(length(auth_key_enc),0)>0 AND coalesce(length(priv_key_enc),0)>0))
);
-- Hedef silinse bile geçmiş çalışmalar ve bağlı gözlemler korunur.
ALTER TABLE discovery_runs ADD COLUMN scan_target_id INTEGER REFERENCES scan_targets(id) ON DELETE SET NULL;
CREATE INDEX ix_runs_target ON discovery_runs(scan_target_id);
