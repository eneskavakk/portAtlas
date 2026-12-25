-- Yerel yapay zekâ yorumu. Karar verisi değildir; yalnızca alarm kartında etiketiyle gösterilir.
CREATE TABLE dos_advice (
 alert_id INTEGER NOT NULL REFERENCES dos_alerts(id), language TEXT NOT NULL CHECK(language IN ('tr','en')),
 model TEXT NOT NULL, advice_json TEXT NOT NULL, requested_by INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL,
 PRIMARY KEY(alert_id, language)
);
