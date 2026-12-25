-- Taramalar arası trafik hızı ve değerlendirmesi; ham sayaçlar counters_json içinde kalır.
ALTER TABLE port_observations ADD COLUMN traffic_json TEXT;

-- DoS şüphesi alarmı: ölçümle açılır, yalnızca sorumlu kararıyla kapanır. active=1 anormalliğin son ölçümde sürdüğünü gösterir.
CREATE TABLE dos_alerts (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 port_id INTEGER NOT NULL REFERENCES switch_ports(id),
 connection_id INTEGER REFERENCES connections(id),
 first_observation_id INTEGER NOT NULL REFERENCES port_observations(id),
 last_observation_id INTEGER NOT NULL REFERENCES port_observations(id),
 kind TEXT NOT NULL CHECK(kind IN ('flood','broadcast','saturation','surge')),
 role TEXT NOT NULL CHECK(role IN ('source','target')),
 severity TEXT NOT NULL CHECK(severity IN ('warning','critical')),
 signals_json TEXT NOT NULL, peak_json TEXT NOT NULL, baseline_json TEXT NOT NULL,
 started_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
 status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','closed')),
 decision TEXT CHECK(decision IN ('attack','expected','false_alarm')),
 decided_by INTEGER REFERENCES users(id), decided_at TEXT, decision_reason TEXT NOT NULL DEFAULT '',
 incident_id INTEGER REFERENCES incidents(id), version INTEGER NOT NULL DEFAULT 1,
 CHECK((status='open') = (decided_at IS NULL))
);
-- Bir portta aynı anda tek açık alarm bulunur; süren anormallik mevcut alarmı günceller.
CREATE UNIQUE INDEX uq_open_dos_alert ON dos_alerts(port_id) WHERE status='open';
CREATE INDEX ix_dos_alert_port ON dos_alerts(port_id, id);
