// Keşif arayüzü: switch gözlemleri, uyuşmazlık kuyruğu, sorumlu kararları ve collector anahtarları.
import { t as tr, msg } from './i18n.js?v=discovery-1';
import { api, session } from './api.js?v=discovery-1';
import { e, date, badge, empty, heading, button, select, input, textarea, table, modal, toast, labels } from './ui.js?v=discovery-1';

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
  data = await api('/discovery/overview');
  const view = new URLSearchParams(location.hash.split('?')[1] || '').get('view');
  const c = data.counts;
  const openItems = data.items.filter(i => i.status === 'open');
  const decided = data.items.filter(i => i.status !== 'open');
  let html = heading(tr('Keşif ve mutabakat'), tr('Switch gözlemlerini kayıtla karşılaştırın; farkları gerekçeli kararla kayda geçirin.'));
  html += msg`<div class="info-line"><span>i</span>Keşif yalnızca switch’lerden salt-okunur SNMPv3 verisi okur; uç cihazlara paket gönderilmez. Uyuşmazlıklar kaydı değiştirmez, sorumlu kararını bekler.</div>`;
  html += msg`<section class="metrics" aria-label="Keşif göstergeleri"><a class="metric ${c.open ? 'attention' : ''}" href="#discovery"><span>Açık uyuşmazlık</span><strong>${c.open}<small>KALEM</small></strong><p>Artık görülmeyen: ${c.not_present}</p></a><a class="metric ${c.unknown_device ? 'attention' : ''}" href="#discovery"><span>Tanımsız cihaz</span><strong>${c.unknown_device}</strong><p>Kayıtta olmayan MAC adresi</p></a><a class="metric" href="#discovery"><span>Yer değişmiş / kayıtsız</span><strong>${c.moved + c.unrecorded}</strong><p>Kayıttan farklı port</p></a><a class="metric" href="#discovery"><span>Kopuk bağlantı</span><strong>${c.link_down}</strong><p>Portu kapalı görünen kayıt</p></a></section>`;
  html += msg`<div class="tabs"><a href="#discovery" class="${view !== 'decided' ? 'active' : ''}">Açık kalemler</a><a href="#discovery?view=decided" class="${view === 'decided' ? 'active' : ''}">Karar verilenler</a></div>`;
  if (view === 'decided') {
    html += msg`<section class="panel"><div class="panel-heading"><h2>Karar verilen kalemler</h2><span>${decided.length}</span></div>${decided.length ? table([tr('Kalem'), tr('Gözlenen'), tr('Karar'), tr('Gerekçe')], decided.map(decidedRow).join('')) : empty(tr('Henüz karar verilmiş kalem yok.'))}</section>`;
  } else {
    html += msg`<section class="panel"><div class="panel-heading"><div><p class="eyebrow">UYUŞMAZLIK KUYRUĞU</p><h2>Kayıt ile gözlem arasındaki farklar</h2></div><span>${openItems.length}</span></div>${openItems.length ? table([tr('Kalem'), tr('Gözlenen'), tr('Kayıttaki'), tr('Son görülme'), tr('İşlem')], openItems.map(openRow).join('')) : empty(tr('Açık uyuşmazlık yok. Kayıt, son gözlemlerle tutarlı.'))}</section>`;
  }
  html += msg`<section class="panel"><div class="panel-heading"><h2>Switch gözlemleri</h2></div>${table([tr('Switch'), tr('Son gözlem'), tr('Kaynak'), tr('Port / MAC')], data.switches.map(s => `<tr><td><a class="record-link mono" href="#switch/${s.id}">${e(s.asset_code)}</a><small>${e(s.name)}</small></td><td>${s.run_id ? date(s.collected_at) : `<span class="muted">${e(tr('Henüz gözlem yok'))}</span>`}</td><td>${s.run_id ? badge(s.source) : '—'}</td><td class="mono">${s.run_id ? `${s.port_count} / ${s.endpoint_count}` : '—'}</td></tr>`).join(''))}</section>`;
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

export const discoveryActions = {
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
