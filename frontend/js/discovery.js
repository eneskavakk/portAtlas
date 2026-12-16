// Keşif arayüzü: switch gözlemleri, uyuşmazlık kuyruğu, sorumlu kararları ve collector anahtarları.
import { t as tr, msg } from './i18n.js?v=discovery-1';
import { api, session } from './api.js?v=discovery-1';
import { e, date, badge, empty, heading, button, select, input, textarea, table, modal, toast, labels } from './ui.js?v=discovery-1';

import { renderRunHistory, resultsLink } from './discovery_runs.js?v=port-control-1';

Object.assign(labels, {
  moved: tr('Yer değişmiş'), unrecorded: tr('Kayıtsız bağlantı'), unknown_device: tr('Tanımsız cihaz'), link_down: tr('Kopuk bağlantı'),
  accepted: tr('Kabul edildi'), dismissed: tr('Reddedildi'), snmp: 'SNMP', file: tr('Dosya'),
});
let data = {}, refresh = () => {};
// Karar düğmelerini sorumluya gösterir; yetkiyi sunucu ayrıca denetler.
const manager = () => session?.role === 'manager';
// Uyuşmazlık kimliğini KSF-001 biçiminde gösterir.
const code = id => `KSF-${String(id).padStart(3, '0')}`;
const port = n => String(n).padStart(2, '0');
// Kabulün kayda ne yapacağını tür bazında açıklar; kullanıcı karar vermeden önce sonucu görür.
const effects = {
  moved: tr('Kabul, aynı kabloyla port taşıma işlemi kaydeder. OT kontrolünde OT02 ve OT06 yeniden incelemeye düşer.'),
  unrecorded: tr('Kabul, seçilen kabloyla yeni bağlantı kaydı açar.'),
  unknown_device: tr('Kabul, cihazı var olan bir makineye ya da yeni makine kaydına arayüz olarak ekler ve bağlantıyı kaydeder.'),
  link_down: tr('Kabul, kayıtlı bağlantıyı sonlandırır. Kablo sahada sökülmediyse kalemi reddedip saha kontrolü isteyin.'),
};

// Keşif modülüne ekran yenileme işlevini verir.
export function configureDiscovery(config) { refresh = config.refresh; }

// Gözlenen tarafı (switch/port, MAC, IP, LLDP adı) tablo hücresi olarak üretir.
function observed(i) {
  const extra = [i.ip, i.lldp_name].filter(Boolean).map(e).join(' · ');
  return `<td><a class="record-link mono" href="#switch/${i.switch_id}">${e(i.switch_code)} / ${port(i.port_number)}</a><small class="mono">${e(i.mac || '—')}${extra ? ' · ' + extra : ''}</small></td>`;
}
// Kayıttaki tarafı üretir: bağlı cihaz, kayıtlı port ve kablo; kayıt yoksa bunu açıkça yazar.
function recorded(i) {
  if (!i.device_id) return msg`<td><span class="muted">Kayıtlı cihaz yok</span></td>`;
  const where = i.recorded_switch_code ? `${e(i.recorded_switch_code)} / ${port(i.recorded_port)} · ${e(i.recorded_cable)}` : tr('Aktif bağlantı kaydı yok');
  return `<td><a class="record-link mono" href="#device/${i.device_id}">${e(i.device_code)}</a><small>${e(i.interface_name)} · ${where}</small></td>`;
}
// Açık kalem satırı: tür, gözlem, kayıt, görülme zamanları ve karar düğmesi.
function openRow(i) {
  const presence = i.still_present ? tr('Son taramada görüldü') : tr('Artık görülmüyor');
  return `<tr><td><span class="mono">${code(i.id)}</span><small>${badge(i.kind)}</small></td>${observed(i)}${recorded(i)}<td>${date(i.last_seen_at)}<small>${e(presence)} · ${e(tr('ilk'))} ${date(i.first_seen_at)}</small></td><td>${manager() ? button(tr('Karar ver'), 'discovery-decide', `data-id="${i.id}"`) : `<span class="muted">${e(tr('Sorumlu kararı bekliyor'))}</span>`}</td></tr>`;
}
// Karar verilmiş kalem satırı: sonuç, karar veren ve gerekçe.
function decidedRow(i) {
  return `<tr><td><span class="mono">${code(i.id)}</span><small>${badge(i.kind)}</small></td>${observed(i)}<td>${badge(i.status)}<small>${e(i.decided_by_name)} · ${date(i.decided_at)}</small></td><td class="wrap">${e(i.decision_reason)}</td></tr>`;
}

// Keşif ekranını üretir; "#discovery?view=decided" karar verilmiş kalemleri listeler.
export async function renderDiscovery(key) {
  const params = new URLSearchParams(location.hash.split('?')[1] || '');
  const view = params.get('view');
  if (view === 'runs') return renderRunHistory(params);
  const [overview, targets] = await Promise.all([api('/discovery/overview'), api('/discovery/targets')]);
  data = {...overview, targets};
  const c = data.counts;
  const openItems = data.items.filter(i => i.status === 'open');
  const decided = data.items.filter(i => i.status !== 'open');
  const results = `<a class="button primary" href="${e(resultsLink())}">${e(tr('Tarama sonuçları'))} →</a>`;
  let html = heading(tr('Keşif ve mutabakat'), tr('Switch gözlemlerini kayıtla karşılaştırın; farkları gerekçeli kararla kayda geçirin.'), results);
  html += msg`<div class="info-line"><span>i</span>Keşif yalnızca switch’lerden salt-okunur SNMPv3 verisi okur; uç cihazlara paket gönderilmez. Uyuşmazlıklar kaydı değiştirmez, sorumlu kararını bekler.</div>`;
  html += msg`<section class="metrics" aria-label="Keşif göstergeleri"><a class="metric ${c.open ? 'attention' : ''}" href="#discovery"><span>Açık uyuşmazlık</span><strong>${c.open}<small>KALEM</small></strong><p>Artık görülmeyen: ${c.not_present}</p></a><a class="metric ${c.unknown_device ? 'attention' : ''}" href="#discovery"><span>Tanımsız cihaz</span><strong>${c.unknown_device}</strong><p>Kayıtta olmayan MAC adresi</p></a><a class="metric" href="#discovery"><span>Yer değişmiş / kayıtsız</span><strong>${c.moved + c.unrecorded}</strong><p>Kayıttan farklı port</p></a><a class="metric" href="#discovery"><span>Kopuk bağlantı</span><strong>${c.link_down}</strong><p>Portu kapalı görünen kayıt</p></a></section>`;
  html += scanPanel();
  html += msg`<div class="tabs"><a href="#discovery" class="${view !== 'decided' ? 'active' : ''}">Açık kalemler</a><a href="#discovery?view=decided" class="${view === 'decided' ? 'active' : ''}">Karar verilenler</a></div>`;
  if (view === 'decided') {
    html += msg`<section class="panel"><div class="panel-heading"><h2>Karar verilen kalemler</h2><span>${decided.length}</span></div>${decided.length ? table([tr('Kalem'), tr('Gözlenen'), tr('Karar'), tr('Gerekçe')], decided.map(decidedRow).join('')) : empty(tr('Henüz karar verilmiş kalem yok.'))}</section>`;
  } else {
    html += msg`<section class="panel"><div class="panel-heading"><div><p class="eyebrow">UYUŞMAZLIK KUYRUĞU</p><h2>Kayıt ile gözlem arasındaki farklar</h2></div><span>${openItems.length}</span></div>${openItems.length ? table([tr('Kalem'), tr('Gözlenen'), tr('Kayıttaki'), tr('Son görülme'), tr('İşlem')], openItems.map(openRow).join('')) : empty(tr('Açık uyuşmazlık yok. Kayıt, son gözlemlerle tutarlı.'))}</section>`;
  }
  html += msg`<section class="panel"><div class="panel-heading"><h2>Switch gözlemleri</h2></div>${table([tr('Switch'), tr('Son gözlem'), tr('Kaynak'), tr('Port / MAC'), tr('Sonuç')], data.switches.map(s => `<tr><td><a class="record-link mono" href="#switch/${s.id}">${e(s.asset_code)}</a><small>${e(s.name)}</small></td><td>${s.run_id ? date(s.collected_at) : `<span class="muted">${e(tr('Henüz gözlem yok'))}</span>`}</td><td>${s.run_id ? badge(s.source) : '—'}</td><td class="mono">${s.run_id ? `${s.port_count} / ${s.endpoint_count}` : '—'}</td><td>${s.run_id ? `<a class="text-link" href="${e(resultsLink({switch_id:s.id,anchor:s.run_id,run:s.run_id}))}">${e(tr('Portları gör'))} →</a>` : '—'}</td></tr>`).join(''))}</section>`;
  if (manager()) {
    html += msg`<section class="panel"><div class="panel-heading"><div><p class="eyebrow">MAKİNE KİMLİKLERİ</p><h2>Collector anahtarları</h2></div>${button(tr('+ Anahtar oluştur'), 'discovery-token')}</div><p class="panel-note">Anahtar yalnızca gözlem gönderebilir; oturum gerektiren hiçbir işleme erişemez. Değeri yalnızca oluşturulduğu anda gösterilir.</p>${data.tokens.length ? table([tr('Ad'), tr('Oluşturan'), tr('Son kullanım'), tr('Durum'), ''], data.tokens.map(t => `<tr><td>${e(t.name)}<small>${date(t.created_at)}</small></td><td>${e(t.created_by_name)}</td><td>${t.last_used_at ? date(t.last_used_at) : '—'}</td><td>${t.revoked_at ? badge(tr('İptal edildi')) : badge(tr('Etkin'))}</td><td>${t.revoked_at ? '' : `<button class="button" data-action="discovery-revoke" data-id="${t.id}">${e(tr('İptal et'))}</button>`}</td></tr>`).join('')) : empty(tr('Henüz collector anahtarı yok.'))}</section>`;
  }
  return { html, after: () => {} };
}

// Karar formunu kalem türüne göre kurar; kabul edilmeyen alanlar sunucuya gönderilmez.
async function decide(target) {
  const item = data.items.find(i => i.id === Number(target.dataset.id));
  const [cables, machines, locations] = await Promise.all([api('/cables'), api('/devices?device_type=machine&active=true'), api('/locations')]);
  const free = cables.filter(k => k.active && !k.connection_id).map(k => [k.id, k.label]);
  let fields = '';
  if (item.kind === 'moved') fields = select('cable_id', tr('Kablo'), [['', msg`Aynı kablo (${item.recorded_cable})`], ...free]);
  if (item.kind === 'unrecorded') fields = select('cable_id', tr('Kablo'), free);
  if (item.kind === 'unknown_device') {
    fields = select('device_id', tr('Makine'), [['', tr('Yeni makine kaydı oluştur')], ...machines.map(d => [d.id, `${d.asset_code} · ${d.name}`])])
      + input('interface_name', tr('Arayüz adı'), 'Ethernet-1', 'required')
      + select('cable_id', tr('Kablo'), free)
      + msg`<p class="full muted">Yeni makine için aşağıdaki alanları doldurun; var olan makine seçtiyseniz boş bırakın.</p>`
      + input('asset_code', tr('Varlık kodu'), '') + input('name', tr('Makine adı'), item.lldp_name || '')
      + select('location_id', tr('Konum'), locations.map(l => [l.id, l.path]))
      + input('brand', tr('Marka'), '') + input('model', tr('Model'), '');
  }
  const summary = msg`<div class="full discovery-summary"><p><strong>${e(labels[item.kind])}</strong> · ${e(item.switch_code)} / Port ${port(item.port_number)} · <span class="mono">${e(item.mac || '—')}</span></p><p class="muted">${e(effects[item.kind])}</p></div>`;
  modal(msg`${code(item.id)} · Uyuşmazlık kararı`, summary + select('decision', tr('Karar'), [['accept', tr('Kabul et ve kayda geçir')], ['dismiss', tr('Reddet (kayıt değişmez)')]]) + fields + textarea('reason', tr('Gerekçe'), '', 'required minlength="3"'), async form => {
    const body = { decision: form.decision, reason: form.reason, version: item.version };
    if (form.decision === 'accept') {
      if (form.cable_id) body.cable_id = Number(form.cable_id);
      if (item.kind === 'unknown_device') {
        body.interface_name = form.interface_name;
        if (form.device_id) body.device_id = Number(form.device_id);
        else body.new_device = { asset_code: form.asset_code, name: form.name, location_id: Number(form.location_id), brand: form.brand, model: form.model };
      }
    }
    await api(`/discovery/items/${item.id}/decision`, { method: 'POST', body });
    toast(form.decision === 'accept' ? tr('Karar kaydedildi; kayıt güncellendi.') : tr('Kalem reddedildi; kayıt değişmedi.'));
    await refresh();
  });
}

// Yalnızca henüz tarama hedefi olmayan etkin switch'leri sunar.
function availableSwitches() {
  return data.switches.filter(s => !data.targets.some(t => t.switch_id === s.id));
}

// Ayarlar ve son deneme sonucu ayrı gösterilir, başarısız deneme son başarıyı silmez.
function targetRow(t) {
  const states = {never: tr('Henüz taranmadı'), running: tr('Taranıyor…'), ok: tr('Başarılı'), error: tr('Hata')};
  const busy = t.last_status === 'running';
  const lastSuccess = t.last_run_id ? `<a class="text-link" href="${e(resultsLink({switch_id:t.switch_id,anchor:t.last_run_id,run:t.last_run_id}))}">${date(t.last_success_at)} ↗</a>` : '—';
  const attrs = `data-id="${t.switch_id}" ${busy ? 'disabled' : ''}`;
  const actions = manager() ? `<td><div class="scan-actions">
    ${button(busy ? states.running : tr('Şimdi tara'), 'scan-now', attrs + (t.switch_active ? '' : ' disabled'))}
    <button class="button" data-action="scan-edit" ${attrs} ${t.switch_active ? '' : 'disabled'}>${e(tr('Düzenle'))}</button>
    <button class="button scan-remove" data-action="scan-delete" ${attrs}>${e(tr('Sil'))}</button></div></td>` : '';
  const keyState = (t.auth_key_set && t.priv_key_set ? tr('Anahtarlar tanımlı') : tr('Anahtar eksik'))
    + (t.port_control ? ' · ' + tr('Port kontrolü açık') : '');
  return `<tr><td><a class="record-link mono" href="#switch/${t.switch_id}">${e(t.switch_code)}</a><small class="mono">${e(t.host)}:${t.snmp_port}</small></td>
    <td>${e(!t.switch_active ? tr('Kullanım dışı') : t.enabled ? tr('Etkin') : tr('Kapalı'))} · ${t.interval_minutes} ${e(tr('dk'))}<small>${e(keyState)}</small></td>
    <td>${t.last_attempt_at ? date(t.last_attempt_at) : '—'}<small>${e(tr('Son başarı'))} · ${lastSuccess}</small></td>
    <td><span class="badge scan-${e(t.last_status)}">${e(states[t.last_status])}</span>${t.last_error ? `<small class="scan-error">${e(tr(t.last_error))}</small>` : ''}</td>${actions}</tr>`;
}

// Hedef ekleme ve yönetim araçları yalnızca IT/OT sorumlusuna gösterilir.
function scanPanel() {
  const add = manager() && availableSwitches().length ? button(tr('Hedef ekle'), 'scan-add') : '';
  const headers = [tr('Switch / Adres'), tr('Zamanlama'), tr('Son deneme'), tr('Durum')];
  if (manager()) headers.push(tr('İşlem'));
  const content = data.targets.length ? table(headers, data.targets.map(targetRow).join('')) : empty(tr('Henüz tarama hedefi yok.'));
  return `<section class="panel scan-panel"><div class="panel-heading"><div><p class="eyebrow">SNMPv3 · authPriv</p><h2>${e(tr('Otomatik tarama'))}</h2></div>${add}</div>${content}</section>`;
}

// Virgülle ayrılmış alanlardan boş girdileri çıkarır.
function listValues(value) {
  return value.split(',').map(part => part.trim()).filter(Boolean);
}

// Bridge ve ön panel numaralarını örnekteki 101=1, 102=2 biçiminden eşleme nesnesine çevirir.
function parsePortMap(text) {
  const mapping = {};
  for (const pair of listValues(text)) {
    const parts = /^([1-9]\d*)\s*=\s*([1-9]\d*)$/.exec(pair);
    if (!parts || Object.hasOwn(mapping, parts[1])) throw new Error(tr('Eşlemeyi 101=1, 102=2 biçiminde girin.'));
    mapping[parts[1]] = Number(parts[2]);
  }
  return mapping;
}

// Kayıtlı SNMP anahtarının kendisi hiçbir zaman tarayıcıya gelmez.
function passwordField(name, label, defined) {
  const hint = defined ? tr('Tanımlı — değiştirmek için yazın') : tr('Eksik — en az 8 karakter');
  return input(name, label, '', `type="password" minlength="8" autocomplete="new-password" placeholder="${e(hint)}"`);
}

// Ekleme ve sürümlü güncelleme için ortak tarama formunu oluşturur.
function editTarget(t = {}) {
  const options = t.id ? [[t.switch_id, t.switch_code]] : availableSwitches().map(s => [s.id, s.asset_code]);
  const mapping = Object.entries(t.port_map || {}).map(([a, b]) => `${a}=${b}`).join(', ');
  const fields = select('switch_id', tr('Switch'), options, t.switch_id, t.id ? 'disabled' : 'required')
    + input('host', tr('Yönetim adresi'), t.host, 'required maxlength="253"')
    + input('snmp_user', tr('SNMPv3 kullanıcısı'), t.snmp_user, 'required maxlength="32" autocomplete="off"')
    + input('snmp_port', tr('SNMP portu'), t.snmp_port ?? 161, 'type="number" min="1" max="65535" required')
    + select('auth_protocol', tr('Kimlik doğrulama'), ['SHA','SHA256','SHA512'].map(p => [p,p]), t.auth_protocol || 'SHA256')
    + select('priv_protocol', tr('Şifreleme'), ['AES128','AES256'].map(p => [p,p]), t.priv_protocol)
    + passwordField('auth_key', tr('Kimlik doğrulama anahtarı'), t.auth_key_set)
    + passwordField('priv_key', tr('Şifreleme anahtarı'), t.priv_key_set)
    + select('port_mode', tr('Port numaralandırma'), [['bridge_port',tr('Bridge portu')], ['if_name',tr('Arayüz adındaki son sayı')]], t.port_mode)
    + input('port_map', tr('Port eşleme (bridge=panel)'), mapping, 'placeholder="101=1, 102=2"')
    + input('ignore_if_prefixes', tr('Atlanacak arayüz ön ekleri'), t.ignore_if_prefixes?.join(', '), 'placeholder="Ap"')
    + input('uplink_ports', tr('Uplink portları'), t.uplink_ports?.join(', '), 'placeholder="9, 10"')
    + input('interval_minutes', tr('Aralık (dakika)'), t.interval_minutes ?? 15, 'type="number" min="1" max="1440" required')
    + `<label class="checkbox-label"><input type="checkbox" name="read_arp" ${t.read_arp !== false ? 'checked' : ''}>${e(tr('ARP tablosunu oku'))}</label>
      <label class="checkbox-label full"><input type="checkbox" name="enabled" ${t.enabled ? 'checked' : ''}>${e(tr('Otomatik taramayı etkinleştir'))}</label>`
    + `<p class="full panel-note">${e(tr('Port kontrolü, okuma kullanıcısından ayrı ve yalnızca ifAdminStatus yazabilen bir SNMPv3 kullanıcısı ister. Uplink portları kapatılamaz.'))}</p>
      <label class="checkbox-label full"><input type="checkbox" name="port_control" ${t.port_control ? 'checked' : ''}>${e(tr('Port aç/kapat yetkisini etkinleştir'))}</label>`
    + input('write_user', tr('SNMPv3 yazma kullanıcısı'), t.write_user, 'maxlength="32" autocomplete="off"')
    + passwordField('write_auth_key', tr('Yazma kimlik doğrulama anahtarı'), t.write_auth_key_set)
    + passwordField('write_priv_key', tr('Yazma şifreleme anahtarı'), t.write_priv_key_set);
  const dialog = modal(t.id ? tr('Hedefi düzenle') : tr('Hedef ekle'), fields, async form => {
    const { switch_id, ...body } = form;
    body.version = t.version;
    body.snmp_port = Number(form.snmp_port);
    body.interval_minutes = Number(form.interval_minutes);
    body.enabled = form.enabled === 'on';
    body.read_arp = form.read_arp === 'on';
    body.port_control = form.port_control === 'on';
    body.port_map = parsePortMap(form.port_map);
    body.ignore_if_prefixes = listValues(form.ignore_if_prefixes);
    const uplinks = listValues(form.uplink_ports);
    if (uplinks.some(n => !/^[1-9]\d*$/.test(n))) throw new Error(tr('Uplink portlarını virgülle ayırın.'));
    body.uplink_ports = [...new Set(uplinks.map(Number))];
    await api(`/discovery/targets/${t.switch_id || switch_id}`, {method: 'PUT', body});
    toast(tr('Tarama ayarları kaydedildi.'));
    await refresh();
  });
  dialog.addEventListener('close', () => dialog.querySelectorAll('input[type=password]').forEach(field => { field.value = ''; }), {once: true});
}

// Tek tarama sürerken aynı satırdan bir kez daha işlem başlatılmasını engeller.
async function scanNow(target) {
  target.closest('tr').querySelectorAll('button').forEach(b => { b.disabled = true; });
  target.textContent = tr('Taranıyor…');
  try {
    const result = await api(`/discovery/targets/${target.dataset.id}/scan`, {method: 'POST'});
    toast(`${tr('Tarama tamamlandı.')} #${result.run_id} · ${tr('Yeni kalem')} ${result.opened} · ${tr('Güncellenen')} ${result.updated} · ${tr('Artık görülmeyen:')} ${result.cleared}`);
  } finally {
    await refresh();
  }
}

// Yalnızca hedef silinir, çalışmalar ve gözlemler korunur.
async function removeTarget(target) {
  if (!window.confirm(tr('Tarama hedefi ve anahtarları silinsin mi? Geçmiş çalışmalar korunur.'))) return;
  await api(`/discovery/targets/${target.dataset.id}`, {method: 'DELETE'});
  toast(tr('Tarama hedefi silindi.'));
  await refresh();
}

// Portu switch üzerinde kapatır/açar; gerekçe ve etki onayı zorunludur, sonuç tekrar okunan durumla bildirilir.
function portAdmin(target) {
  const {switch: switchId, port: number, label, enable} = target.dataset;
  const enabling = enable === 'true';
  const warning = enabling
    ? tr('Port switch üzerinde yeniden açılır (no shutdown). Bağlı cihaz ağa geri döner.')
    : tr('Port switch üzerinde kapatılır (shutdown). Bağlı makine ağ bağlantısını hemen kaybeder; üretim durabilir. Değişiklik switch yeniden başlatılırsa geri alınır.');
  const fields = `<div class="full discovery-summary port-admin-${enabling ? 'enable' : 'disable'}"><p><strong>${e(label)}</strong> · ${e(enabling ? tr('Portu aç') : tr('Portu kapat'))}</p><p class="muted">${e(warning)}</p></div>`
    + textarea('reason', tr('Gerekçe'), '', 'required minlength="3"')
    + `<label class="checkbox-label full"><input type="checkbox" name="confirm" required>${e(tr('Etkisini kontrol ettim, işlemi onaylıyorum.'))}</label>`;
  modal(enabling ? tr('Portu aç') : tr('Portu kapat'), fields, async form => {
    const result = await api(`/discovery/targets/${switchId}/ports/${number}/admin`, {method: 'POST', body: {enabled: enabling, reason: form.reason}});
    const link = {up: tr('Bağlı'), down: tr('Bağlantı yok')}[result.oper_status] || tr('Bilinmiyor');
    toast(`${label}: ${enabling ? tr('Port açıldı.') : tr('Port kapatıldı.')} ${tr('Bağlantı durumu')}: ${link}`);
    await refresh();
  });
}

export const discoveryActions = {
  'port-admin': portAdmin,
  'scan-add': () => editTarget(),
  'scan-edit': target => editTarget(data.targets.find(t => t.switch_id === Number(target.dataset.id))),
  'scan-now': scanNow,
  'scan-delete': removeTarget,
  'discovery-decide': decide,
  // Yeni anahtar oluşturur ve düz değeri tek seferlik gösterir.
  'discovery-token': () => modal(tr('Collector anahtarı oluştur'), input('name', tr('Anahtar adı'), '', 'required minlength="3" placeholder="Hat 2 collector"'), async form => {
    const created = await api('/discovery/tokens', { method: 'POST', body: form });
    await refresh();
    // Form penceresi kapandıktan sonra anahtar ayrı pencerede gösterilir; sayfa yenilenince tekrar görüntülenemez.
    setTimeout(() => modal(tr('Anahtar oluşturuldu'), msg`<p class="full">Bu değeri şimdi collector makinesindeki PORTATLAS_COLLECTOR_TOKEN ortam değişkenine kaydedin. Tekrar gösterilmez.</p><label class="full">Anahtar<input class="mono" readonly value="${e(created.token)}"></label>`, async () => {}), 0);
  }),
  // Anahtarı onay sonrası kalıcı olarak iptal eder.
  'discovery-revoke': async target => {
    if (!window.confirm(tr('Anahtar kalıcı olarak iptal edilsin mi? Bu anahtarı kullanan collector gözlem gönderemez.'))) return;
    await api(`/discovery/tokens/${target.dataset.id}/revoke`, { method: 'POST' });
    toast(tr('Anahtar iptal edildi.'));
    await refresh();
  },
};
