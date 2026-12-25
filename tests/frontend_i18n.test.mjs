// Dil testleri: kalıcılık varsayılanları, statik çeviri ve kullanıcı verisinin korunması denetlenir.
import test from 'node:test';
import assert from 'node:assert/strict';
// Tarayıcı depolaması kontrollü taklit edilir; her modül örneği başlangıç tercihini ayrı okur.
let storedLanguage = 'en';
globalThis.localStorage = { getItem: () => storedLanguage };
const english = await import('../frontend/js/i18n.js?test=en');
storedLanguage = 'tr';
const turkish = await import('../frontend/js/i18n.js?test=tr');

test('language defaults to Turkish and uses a saved English preference', () => {
  assert.equal(turkish.language, 'tr');
  assert.equal(english.language, 'en');
  assert.equal(turkish.t('Cihaz envanteri'), 'Cihaz envanteri');
  assert.equal(english.t('Cihaz envanteri'), 'Device inventory');
  assert.equal(english.locale(), 'en-GB');
  assert.equal(turkish.locale(), 'tr-TR');
});
// Türkçe kullanıcı metni İngilizce şablona eklense de değişmemeli ve HTML kaçışı korunmalıdır.
test('template interpolation preserves user data and HTML-safe values', () => {
  const name = 'Açık · Üretim Hattı &lt;CNC&gt;';
  assert.equal(english.msg`<h2>Güvenlik bulguları</h2><p>${name}</p>`, `<h2>Security findings</h2><p>${name}</p>`);
  assert.equal(english.msg`${0} kayıt`, '0 records');
  assert.equal(english.msg`<button aria-label="${name} kaydını aç">Kaydet</button>`, `<button aria-label="${name} open record">Save</button>`);
});
// FR adları ve değişken kimlik içeren backend hataları doğru çevrilmelidir.
test('security terminology and interpolated API errors are localized', () => {
  assert.equal(english.t('SL-A · Mevcut'), 'SL-A · Current');
  assert.equal(english.t('Kaynak kullanılabilirliği'), 'Resource availability');
  assert.equal(english.t('Bu hedef ve FR için açık aksiyon var: OT-001. Mevcut kaydı kullanın.'), 'An open action already exists for this target and FR: OT-001. Use the existing record.');
  assert.equal(english.t('Value error, Zone veya conduit seçin.'), 'Value error, Select a zone or conduit.');
});
test('language switch exposes an accessible state', () => {
  assert.match(english.languageToggle(), /aria-pressed="true"/);
  assert.match(turkish.languageToggle(), /aria-pressed="false"/);
  assert.match(english.languageToggle(), /Switch to Turkish/);
});
// Gizlilik ayarı gibi nedenlerle depolama okunamazsa uygulama güvenli varsayılanla açılmalıdır.
test('unavailable storage falls back to Turkish', async () => {
  globalThis.localStorage = {getItem: () => {throw new Error('storage unavailable');}};
  const fallback = await import('../frontend/js/i18n.js?test=fallback');
  assert.equal(fallback.language, 'tr');
});

// İngilizce hedef listesinde rol denetimi ve parola alanları günlük kullanıcı akışını korur.
test('scan targets show translated controls only for managers and never prefill keys', async () => {
  globalThis.localStorage = {getItem: () => 'en'};
  globalThis.location = {hash: '#discovery'};
  const {setSession} = await import('../frontend/js/api.js?v=discovery-1');
  const {renderDiscovery, discoveryActions} = await import('../frontend/js/discovery.js');
  const target = {switch_id: 8, id: 1, switch_active: true, switch_code: 'IE3300', host: '192.0.2.1', snmp_port: 161,
    interval_minutes: 15, last_status: 'never', auth_key_set: true, priv_key_set: false, port_map: {'101':1}, ignore_if_prefixes: ['Ap']};
  const overview = {counts: {open: 0, not_present: 0, unknown_device: 0, moved: 0, unrecorded: 0, link_down: 0},
    switches: [{id: 8, asset_code: 'IE3300'}, {id: 9, asset_code: 'SW9'}], items: [], tokens: []};
  globalThis.fetch = async url => ({ok:true, json: async () => url.endsWith('/targets') ? [target] : overview});
  setSession({role: 'technician'});
  const tech = (await renderDiscovery()).html;
  assert.match(tech, /Automatic scanning/);
  assert.match(tech, /Not scanned yet/);
  assert.doesNotMatch(tech, /data-action="scan-/);
  setSession({role: 'manager'});
  const html = (await renderDiscovery()).html;
  for (const text of ['Scan now', 'Edit', 'Delete', 'Add target', 'Last attempt', 'Last success']) assert.ok(html.includes(text), text);
  const dialog = {querySelectorAll: () => [], querySelector: () => dialog, addEventListener() {}, showModal() {}};
  globalThis.window = dialog;
  globalThis.document = dialog;
  discoveryActions['scan-edit']({dataset: {id: '8'}});
  assert.equal(dialog.innerHTML.match(/value="" type="password"/g).length, 4);
  assert.match(dialog.innerHTML, /Enable port shutdown\/no shutdown/);
  assert.match(dialog.innerHTML, /Configured — type to replace/);
  assert.match(dialog.innerHTML, /Missing — at least 8 characters/);
  assert.match(dialog.innerHTML, /101=1/);
  assert.doesNotMatch(dialog.innerHTML, /undefined/);
  discoveryActions['scan-add']();
  assert.match(dialog.innerHTML, /SW9/);
  assert.doesNotMatch(dialog.innerHTML, /IE3300/);
});

// Salt okunur sonuç görünümü port kümelerini, geçmiş gezintisini ve güvenli metinleri korur.
test('scan results include all ports, multiple MACs, filters and safe labels', async () => {
  globalThis.localStorage = {getItem: () => 'en'};
  globalThis.location = {hash:'#discovery?view=runs'};
  const {setSession} = await import('../frontend/js/api.js?v=discovery-1');
  setSession({role: 'technician'});
  const {renderDiscovery} = await import('../frontend/js/discovery.js');
  const summary = {id:12, switch_id:8, switch_code:'PA-IE3300-01', switch_model:'IE-3300-8U2X', source:'snmp',
    endpoint_count:2, collected_at:'2026-12-16T10:00:00Z'};
  const endpoint = {mac:'AA:BB:CC:11:22:33', ip:'192.0.2.20', lldp_name:'<img src=x>', current_devices:[]};
  const detail = {...summary, ports:[
    {port_number:1, oper_status:'unknown', endpoints:[]},
    {port_number:3, oper_status:'down', endpoints:[]},
    {port_number:10, oper_status:'up', uplink:true, endpoints:[endpoint, {...endpoint, mac:'AA:BB:CC:11:22:44'}]}
  ]};
  const history = {runs:[summary], switches:[{id:8,asset_code:'PA-IE3300-01'}], page:1, pages:2, total:12, anchor:12};
  const requests = [];
  globalThis.fetch = async (url, options) => {
    requests.push([url, options.method]);
    return {ok:true, json:async () => url.endsWith('/12') ? detail : history};
  };
  const {html, after} = await renderDiscovery();
  assert.deepEqual(requests, [['/api/discovery/runs','GET'], ['/api/discovery/runs/12','GET']]);
  for (const text of ['Scan results','Scan history','Te1/1','Gi1/3','Gi1/10','Uplink','Unknown','Down','Up','Older',
    'AA:BB:CC:11:22:33','AA:BB:CC:11:22:44','192.0.2.20','&lt;img src=x&gt;','anchor=12&amp;page=2']) assert.ok(html.includes(text), text);
  assert.doesNotMatch(html, /<img |undefined|scan-now|discovery-decide/);
  const search = {value:'', addEventListener(_, fn) { this.input = fn; }};
  const down = {dataset:{status:'down'}, addEventListener(_, fn) {this.click = fn;}, setAttribute() {}};
  const table = {};
  globalThis.document = {querySelector: id => ({'#run-search':search, '#run-table':table})[id], querySelectorAll: () => [down]};
  after();
  search.value = '22:44';
  search.input();
  assert.match(table.innerHTML, /Gi1\/10/);
  assert.doesNotMatch(table.innerHTML, /Te1\/1/);
  down.click();
  assert.match(table.innerHTML, /No ports match/);
  search.value = '';
  search.input();
  assert.match(table.innerHTML, /Gi1\/3/);
  assert.doesNotMatch(table.innerHTML, /Gi1\/10/);
  assert.equal(requests.length, 2);
  history.runs = [];
  history.total = 0;
  assert.match((await renderDiscovery()).html, /No scans recorded yet/);
});

// Port kontrolü yalnızca sorumluya ve hedefte açıksa görünür; uplink portu kapatılamaz, kapatılan port açılabilir.
test('port control buttons respect role, target setting and uplink protection', async () => {
  globalThis.localStorage = {getItem: () => 'en'};
  globalThis.location = {hash:'#discovery?view=runs'};
  const {setSession} = await import('../frontend/js/api.js?v=discovery-1');
  const {renderDiscovery} = await import('../frontend/js/discovery.js');
  const summary = {id:12, switch_id:8, switch_code:'PA-IE3300-01', switch_model:'IE-3300-8U2X', source:'snmp', endpoint_count:0, collected_at:'2026-12-16T10:00:00Z'};
  const detail = {...summary, ports:[
    {port_number:3, oper_status:'up', endpoints:[]},
    {port_number:4, oper_status:'down', endpoints:[]},
    {port_number:10, oper_status:'up', uplink:true, endpoints:[]}]};
  const history = {runs:[summary], switches:[{id:8,asset_code:'PA-IE3300-01'}], page:1, pages:1, total:1, anchor:12};
  const target = {switch_id:8, switch_active:true, port_control:true, uplink_ports:[10]};
  const actions = [{port_number:4, action:'disable', status:'ok', actor_name:'Ayşe', created_at:'2026-12-16T11:00:00Z'}];
  globalThis.fetch = async url => ({ok:true, json:async () => url.endsWith('/port-actions') ? actions : url.endsWith('/targets') ? [target] : url.endsWith('/12') ? detail : history});
  setSession({role: 'manager'});
  const html = (await renderDiscovery()).html;
  assert.match(html, /Port control/);
  assert.match(html, /data-action="port-admin" data-switch="8" data-port="3" data-enable="false"/);
  assert.doesNotMatch(html, /data-port="10" data-enable="false"/);
  assert.doesNotMatch(html, /data-port="4" data-enable="false"/);
  assert.match(html, /data-port="4" data-enable="true"/);
  assert.match(html, /Shut down from PortAtlas · Ayşe/);
  target.port_control = false;
  assert.doesNotMatch((await renderDiscovery()).html, /port-admin/);
  setSession({role: 'technician'});
  target.port_control = true;
  assert.doesNotMatch((await renderDiscovery()).html, /port-admin/);
});

test('topology escapes observed data and separates inventory from observations',async()=>{
  const {diagram,portView}=await import('../frontend/js/network.js');
  const p={id:1,number:5,asset_code:'CNC-014',connection_id:1,device_id:2,cable_label:'KBL-0087',
    endpoints:[{mac:'AA:BB:CC:11:22:33',lldp_name:'<script>bad()</script>'}],
    health:{state:'warning',observation_id:1,counters:{fcs:44},delta:{fcs:30}}};
  const s={id:4,asset_code:'SW-A',ports:[p]};
  assert.match(diagram([s]),/#device\/2/);
  assert.match(diagram([s]),/KBL-0087/);
  assert.match(diagram([s]),/#health\?switch=4&port=5/);
  const observed=diagram([s],'','observed');
  assert.doesNotMatch(observed,/<script>|KBL-0087/);
  assert.match(observed,/&lt;script&gt;/);
  assert.match(portView(s,p,[]),/net-incident/);
  assert.doesNotMatch(portView(s,{...p,incident_id:7},[]),/net-incident/);
});

test('a switch uplink opens the downstream switch and does not count as a machine',async()=>{
  const {diagram}=await import('../frontend/js/network.js');
  const p={id:1,number:1,asset_code:'SW-B',connection_id:1,device_id:2,device_type:'switch',cable_label:'KBL-0100',
    endpoints:[],uplink:true,health:{state:'missing'}};
  const html=diagram([{id:1,asset_code:'SW-A',ports:[p]}]);
  assert.match(html,/#switch\/2/);
  assert.match(html,/1 switch · 0 /);
  assert.match(diagram([{id:3,asset_code:'PA-IE3300-01',ports:[]}],'ie3300'),/PA-IE3300-01/);
});

test('VLAN filters keep a single shared trunk and separate access ports',async()=>{
  const {diagram}=await import('../frontend/js/network.js');
  const makePort = (number,ids)=>({id:number,number,endpoints:[],health:{state:'missing'},
    vlan:{mode:ids.length===1?'access':'trunk',members:ids.map(id=>({id,name:'<test>',tagged:ids.length>1}))}});
  const switches=[{id:7,asset_code:'SW-VLAN',ports:[makePort(1,[10]),makePort(2,[20]),makePort(3,[10,20])]}];
  const all=diagram(switches,'','all',0);
  assert.equal((all.match(/class="net-hub"/g)||[]).length,1);
  assert.equal((all.match(/class="net-branch /g)||[]).length,3);
  assert.equal((all.match(/class="vlan-group /g)||[]).length,3);
  assert.equal((all.match(/class="trunk-lane /g)||[]).length,2);
  assert.match(all,/vlan-group vc-teal.*trunk-group.*vlan-group vc-blue/s);
  assert.doesNotMatch(diagram(switches),/vlan-routes|trunk-lanes/);
  assert.doesNotMatch(all,/<test>/);
  for(const vid of [10,20]){
    const filtered=diagram(switches,'','all',vid);
    assert.match(filtered,/Port 03 · Trunk/);
    assert.match(filtered,new RegExp('Port 0'+(vid/10)+' · Access'));
    assert.equal((filtered.match(/ · Access/g)||[]).length,1);
    assert.match(filtered,/VLAN 10/);
    assert.match(filtered,/VLAN 20/);
    assert.equal((filtered.match(/class="trunk-lane [^"]*is-muted/g)||[]).length,1);
  }
  const many=[{id:8,asset_code:'SW-CORE',ports:[makePort(15,[10,20,30,40,50])]}];
  const trunk=diagram(many,'','all',50);
  assert.equal((trunk.match(/class="trunk-lane /g)||[]).length,4);
  assert.match(trunk, /trunk-lanes.*VLAN 50.*<div class="net-node"/s);
  assert.match(trunk, /class="vlan-tags".*VLAN 40/s);
});

// CSV ilk satırda başlık taşır, sıralanabilir tarih kullanır ve formül gibi başlayan hücreleri etkisizleştirir.
test('report exports are sorted, Excel-safe and translated', async () => {
  globalThis.localStorage = {getItem: () => 'en'};
  const {csv, connectionCsv, incidentCsv, printDocument} = await import('../frontend/js/report.js');
  assert.equal(csv(['A'], [['=1+1'], ['  @x'], ['a"b;c'], [null]]), '\uFEFF"A"\r\n"\'=1+1"\r\n"\'  @x"\r\n"a""b;c"\r\n""\r\n');
  const link = {switch_code: 'SW-2', port_number: 10, asset_code: 'CNC', device_name: '<b>Açık</b>', location_name: 'Hat', interface_name: 'Eth',
    interface_ip: '192.0.2.5', interface_mac: 'AA:BB', cable_label: 'K1', verification: 'verified', verified_at: '2026-12-23T08:00:00+00:00', verifier: 'Ada', started_at: '2026-12-22T21:30:00+00:00'};
  const links = [link, {...link, port_number: 2, verified_at: null, verifier: null, verification: 'pending'}];
  const lines = connectionCsv(links).split('\r\n');
  assert.match(lines[0], /^\uFEFF"Switch";"Port";"Machine"/);
  assert.match(lines[1], /^"SW-2";"2";.*"Awaiting verification";"";"";/);
  assert.match(lines[2], /"192\.0\.2\.5";"AA:BB";"K1";"Verified";"2026-12-23 11:00";"Ada";"2026-12-23 00:30"$/);
  const incident = {id: 1, title: 'T', asset_code: 'CNC', priority: 'high', status: 'resolved', created_at: link.started_at, resolved_at: link.verified_at, resolution: 'ok'};
  const incidents = [incident, {...incident, id: 2, status: 'open', resolved_at: null}];
  assert.match(incidentCsv(incidents).split('\r\n')[1], /^"ARZ-002"/);
  const html = printDocument(links, incidents, 'Ada');
  assert.match(html, /Connection and incident report/);
  assert.match(html, /&lt;b&gt;Açık&lt;\/b&gt;/);
  assert.match(printDocument([], [], 'Ada'), /No incident records\./);
});

// MAC kaydı zaman aşımına uğrayan sessiz cihazın portu haritadan kaybolmaz; bağlantısız boş port çizilmez.
test('topology keeps connected ports without a learned MAC', async () => {
  globalThis.localStorage = {getItem: () => 'en'};
  const {diagram} = await import('../frontend/js/network.js');
  const port = (number, oper_status) => ({id: number, number, oper_status, uplink: false, connection_id: null, endpoints: [], neighbor: '', vlan: null, health: {state: 'partial', counters: {}}});
  const switches = [{id: 1, asset_code: 'SW', name: 'SW', location: 'Lab', ports: [port(7, 'down'), port(8, 'up'), port(9, 'unknown')]}];
  for (const filter of ['all', 'observed']) {
    const html = diagram(switches, '', filter);
    assert.match(html, /Port 08/);
    assert.match(html, /Connected device/);
    assert.match(html, /No MAC seen in last scan/);
    assert.doesNotMatch(html, /Port 0[79]/);
  }
});

// DoS ekranı kullanıcı verisini kaçırır, kararı yalnızca sorumluya açar ve eksik ölçümü sıfır çizmez.
test('DoS screen is translated, escapes data and respects roles', async () => {
  globalThis.localStorage = {getItem: () => 'en'};
  globalThis.location = {hash: '#dos'};
  const {setSession} = await import('../frontend/js/api.js?v=discovery-1');
  const {renderDos, chart} = await import('../frontend/js/dos.js');
  const alert = {id: 4, port_id: 9, switch_id: 2, switch_code: 'SW1', port_number: 7, device_id: 3, device_code: 'PC<1>', device_name: 'Açık <b>', zone: null, kind: 'flood', role: 'source',
    severity: 'critical', active: 1, can_disable: true, macs: ['AA:BB:CC:00:00:01'], started_at: '2026-12-23T10:00:00Z', last_seen_at: '2026-12-23T10:01:00Z', version: 1,
    signals: [{kind: 'flood', role: 'source', metric: 'rx_pps', value: 30000, limit: 5000, severity: 'critical'}]};
  const point = (minute, rx) => ({collected_at: `2026-12-23T10:0${minute}:00Z`, state: 'normal', ...(rx == null ? {} : {rates: {rx_pps: rx, tx_pps: 5}})});
  const points = [point(0), point(1, 10), point(2, 20), point(3), point(4, 30), point(5, 40)];
  const data = {switches: [{id: 2, asset_code: 'SW1', run_id: 1, collected_at: '2026-12-23T10:05:00Z', scan_enabled: 0}], alerts: [alert], closed: [],
    ports: [{id: 9, switch_id: 2, number: 7, device_id: 3, device_code: 'PC<1>', traffic: {state: 'alert', seconds: 60, rates: {rx_pps: 30000}, normal: {}}}]};
  globalThis.fetch = async url => ({ok: true, json: async () => url.includes('/ports/') ? points : data});
  setSession({role: 'technician'});
  const tech = (await renderDos()).html;
  assert.match(tech, /Packet flood/);
  assert.match(tech, /Automatic scanning is off: SW1/);
  assert.match(tech, /PC&lt;1&gt;/);
  assert.doesNotMatch(tech, /<b>\s*·|PC<1>|undefined|NaN|dos-decide|port-admin/);
  assert.match(tech, /data-action="dos-explain" data-id="4"/);
  assert.doesNotMatch(tech, /dos-advice/);
  alert.advice = {en: {measured: 'Çok <img src=x onerror=1> traffic', causes: ['<b>x</b>'], checks: ['ok'], model: 'm', created_at: '2026-12-23T10:02:00Z'}, tr: {}};
  setSession({role: 'manager'});
  const html = (await renderDos()).html;
  assert.match(html, /AI explanation.*May be wrong/);
  assert.match(html, /&lt;img src=x/);
  assert.doesNotMatch(html, /<img|<b>x/);
  assert.match(html, /data-action="dos-decide"/);
  assert.match(html, /data-action="port-admin" data-switch="2" data-port="7" data-label="SW1 \/ Port 7" data-enable="false"/);
  assert.equal(chart(points, 'pps').match(/<path d="([^"]+)"/)[1].match(/M/g).length, 2);
});

// Sohbet cevabı kayıt metnini kaçırır ve yalnızca uygulama içi bağlantı verir.
test('chat replies escape records and only link inside the app', async () => {
  globalThis.localStorage = {getItem: () => 'en'};
  const {reply} = await import('../frontend/js/chat.js');
  const html = reply({text: 'I found 9', understood: 'Changes <x>', total: 9, link: '#history', ai: false, rows: [
    {title: '<img src=x>', detail: '<b>neden</b>', time: '2026-12-23T10:00:00Z', link: '#device/3'}, {title: 'kötü', detail: '', time: null, link: 'javascript:alert(1)'}]});
  assert.match(html, /href="#device\/3"/);
  assert.match(html, /href="#history"/);
  assert.match(html, /9 records, showing the first 2/);
  assert.doesNotMatch(html, /<img|<b>neden|<x>|javascript:|undefined/);
});
