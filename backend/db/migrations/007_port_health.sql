-- Geçmiş ölçümü bugün takılı bir kabloya atfetmemek için bağlamı gözlemle sakla.
ALTER TABLE port_observations ADD COLUMN port_id INTEGER REFERENCES switch_ports(id);
ALTER TABLE port_observations ADD COLUMN connection_id INTEGER REFERENCES connections(id);
ALTER TABLE port_observations ADD COLUMN counters_json TEXT;
ALTER TABLE port_observations ADD COLUMN health_json TEXT;
ALTER TABLE port_observations ADD COLUMN neighbor TEXT;
ALTER TABLE port_observations ADD COLUMN sampled_at REAL;
CREATE INDEX ix_port_samples ON port_observations(port_id, sampled_at DESC, id DESC);
CREATE INDEX ix_switch_sample_time ON discovery_runs(switch_id, julianday(collected_at) DESC, id DESC);

-- Tekrarlanan tıklamada aynı ölçüm için ikinci bir arıza oluşturulamaz.
CREATE TABLE health_incidents (
 observation_id INTEGER PRIMARY KEY REFERENCES port_observations(id),
 incident_id INTEGER NOT NULL UNIQUE REFERENCES incidents(id)
);
