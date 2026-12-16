"""Ağ bağlantısı kurmadan gerçek API, SQLite ve SNMP tablo ayrıştırma testleri."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest

from backend.services.port_health import evaluate
from collector.portatlas_collector import OIDS, build_snapshot
from tests.test_core import app, change, client, login  # noqa: F401
from tests.test_discovery import snapshot, post_run, token, walks


def sample(c, key, count, minutes=0, **fields):
    stamp = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    port = dict(number=5, oper_status='up', counters=dict(fcs=count, **fields))
    response = post_run(c,key,snapshot(collected_at=stamp.isoformat(),ports=[port],endpoints=[]))
    assert response.status_code == 201, response.text
    return c.get('/api/network').json()[0]['ports'][4]['health']


def incident(h):
    return f"/api/port-health/{h['observation_id']}/incident"


def test_collector_health_index_and_optional_neighbor():
    raw = walks()
    raw['fcs'] = [(OIDS['fcs']+'.103', 17)]
    raw['uptime'] = [(OIDS['uptime']+'.0', 67000)]
    raw['q_fdb_port'] = []
    ports = build_snapshot({'asset_code':'SW','port_mode':'if_name','port_map':{'3':8}}, raw)['ports']
    assert ports[2]['number']==8
    assert ports[2]['neighbor']=='cnc-014'
    assert ports[2]['counters']==dict(fcs=17,if_index=103,uptime=67000)
    assert 'counters' not in ports[0]


@pytest.mark.parametrize('before,after,state', [
    ({}, {}, 'missing'),
    ({'fcs':7}, {'fcs':7}, 'stable'),
    ({'fcs':7}, {'fcs':4}, 'reset'),
    ({'uptime':100,'fcs':0}, {'uptime':10,'fcs':120}, 'reset'),
    ({'discontinuity':1,'fcs':0}, {'discontinuity':2,'fcs':120}, 'reset'),
    ({'if_index':1,'fcs':0}, {'if_index':2,'fcs':120}, 'reset'),
    ({'in_errors':0}, {'in_errors':112}, 'watch'),
    ({'out_discards':0}, {'out_discards':10000}, 'discard'),
    ({'alignment':0}, {'alignment':15}, 'warning'),
    ({'fcs':0}, {'fcs':130}, 'critical'),
    ({'fcs':0}, {'fcs':1}, 'watch'),
])
def test_rules(before,after,state):
    assert evaluate(after,before,900)["state"]==state


def test_physical_rate_and_denominator():
    before = dict(fcs=50,rx_unicast=0,rx_multicast=0,rx_broadcast=0)
    after = dict(before, fcs=55,rx_unicast=49995)
    result = evaluate(after,before,300)
    assert result['state']=='warning' and result['fcs_ppm']==100
    assert evaluate(after,before,900)['state']=='watch'
    assert evaluate(after,before,0)['state']=='baseline'


def test_offline_topology_and_access(app, client):
    with TestClient(app) as anon:
        assert anon.get('/api/network').status_code == 401
        assert anon.get('/api/ports/5/health').status_code == 401
        login(anon,'teknisyen')
        s = anon.get('/api/network').json()[0]
        assert s['run_id'] is None
        p = s['ports'][4]
        assert (p['cable_label'],p['asset_code'],p['health']['state'])==('KBL-0087','CNC-014','missing')
        assert anon.get('/api/ports/5/health').json() == []
        assert anon.post('/api/port-health/1/incident',headers={'X-CSRF-Token':'invalid'}).status_code == 403


def test_health_incident_idempotence_and_history(client):
    key=token(client)
    first=sample(client,key,15,-30)
    assert first['state']=='baseline'
    assert client.post(incident(first)).status_code==422
    h=sample(client,key,200,-15)
    assert h['state']=='critical'
    result=client.post(incident(h)).json()
    assert client.post(incident(h)).json()==result
    newer=sample(client,key,310)
    assert client.post(incident(newer)).json()==result
    assert client.get('/api/network').json()[0]['ports'][4]['incident_id']==result['id']
    detail=client.get('/api/incidents/'+str(result['id'])).json()
    assert detail['incident']['device_id']==1 and 'KBL-0087' in detail['incident']['title']
    assert 'FCS +185' in detail['incident']['description']
    assert detail['events'][0]['action']=='create'
    history=client.get('/api/ports/5/health').json()
    assert [r['counters']['fcs'] for r in history]==[310,200,15]


def test_reject_stale_and_changed_cable(client):
    key=token(client)
    sample(client,key,0,-40)
    alert=sample(client,key,200,-25)
    newer=sample(client,key,450,-10)
    assert client.post(incident(alert)).status_code==409
    assert client.post('/api/connection-changes',json=change(kind='replace_cable',port_id=5,cable_id=6)).status_code==200
    assert client.post(incident(newer)).status_code==409
    assert client.get('/api/network').json()[0]['ports'][4]['health']['state']=='changed'
    assert sample(client,key,980)['state']=='baseline'
    history=client.get('/api/ports/5/health').json()
    assert history[0]['cable_label']=='KBL-0092' and history[1]['cable_label']=='KBL-0087'


def test_delayed_measurement_and_invalid_counters(client):
    key=token(client)
    sample(client,key,32,-10)
    latest=sample(client,key,45)
    assert sample(client,key,100,-30)==latest
    for invalid in [-1,2**32,True,'0']:
        assert post_run(client,key,snapshot(ports=[dict(number=5,oper_status='up',counters={'fcs':invalid})])).status_code==422


def test_topology_keeps_observed_mac_separate_from_recorded_cable(client):
    post_run(client, token(client), snapshot())
    ports = client.get('/api/network').json()[0]['ports']
    assert ports[4]['asset_code']=='CNC-014' and ports[4]['cable_label']=='KBL-0087'
    assert ports[6]['connection_id'] is None
    observed=ports[6]['endpoints'][0]
    assert observed['asset_code']=='CNC-014' and observed['registered_port']==ports[4]['id']
    assert ports[8]['endpoints'][0]['match']=='unknown'
    assert ports[0]['uplink']
