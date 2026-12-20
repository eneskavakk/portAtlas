-- VLAN üyeliği yalnızca ilgili portun o taramadaki gözlemidir. NULL bilinmeyen yapılandırmadır.
ALTER TABLE port_observations ADD COLUMN vlan_json TEXT;
