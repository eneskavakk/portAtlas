-- Port açma/kapatma, okuma kullanıcısından ayrı ve yalnızca ifAdminStatus yazabilen bir SNMPv3 kullanıcısıyla yapılır.
ALTER TABLE scan_targets ADD COLUMN port_control INTEGER NOT NULL DEFAULT 0 CHECK(port_control IN (0,1));
ALTER TABLE scan_targets ADD COLUMN write_user TEXT NOT NULL DEFAULT '' CHECK(length(write_user) <= 32);
ALTER TABLE scan_targets ADD COLUMN write_auth_key_enc TEXT;
ALTER TABLE scan_targets ADD COLUMN write_priv_key_enc TEXT;

-- Her açma/kapatma denemesi sonucu ve gerekçesiyle saklanır; başarısız denemeler de kayıt altındadır.
CREATE TABLE port_admin_actions (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 switch_id INTEGER NOT NULL REFERENCES devices(id),
 port_number INTEGER NOT NULL CHECK(port_number>0),
 if_index INTEGER,
 action TEXT NOT NULL CHECK(action IN ('disable','enable')),
 reason TEXT NOT NULL CHECK(length(trim(reason)) >= 3),
 status TEXT NOT NULL CHECK(status IN ('ok','error')),
 admin_status TEXT CHECK(admin_status IN ('up','down','testing','unknown')),
 oper_status TEXT CHECK(oper_status IN ('up','down','unknown')),
 error TEXT,
 actor_id INTEGER NOT NULL REFERENCES users(id),
 created_at TEXT NOT NULL
);
CREATE INDEX ix_port_actions_switch ON port_admin_actions(switch_id, port_number, id);
