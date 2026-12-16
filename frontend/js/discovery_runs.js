// Keşif geçmişi yalnızca kayıtlı gözlemleri okur, switch'e yeni istek göndermez.
import { t as tr, locale } from './i18n.js?v=discovery-1';
import { api, session } from './api.js?v=discovery-1';
import { e, empty, heading, table, labels } from './ui.js?v=discovery-1';

const stamp = new Intl.DateTimeFormat(locale(), {dateStyle:'medium', timeStyle:'medium', timeZone:'Europe/Istanbul'});
const states = {up: tr('Bağlı'), down: tr('Bağlantı yok'), unknown: tr('Bilinmiyor'), missing: tr('Durum alınmadı')};

// Seçilen taramayı, cihazı ve sayfayı tarayıcının geri tuşuyla da açılabilir kılar.
export function resultsLink({switch_id, anchor, page, run} = {}) {
  const params = new URLSearchParams({view:'runs'});
  for (const [key, value] of Object.entries({switch_id, anchor, page, run})) {
    if (value) params.set(key, value);
  }
  return '#discovery?' + params.toString();
}

// Geçmiş sayfaları arasında dolaşırken yeni sonuçlar kullanıcının seçimini değiştirmez.
function historyPanel(history, switchId, selected) {
  const {switches, runs, page, pages, anchor, total} = history;
  const scope = {switch_id: switchId, anchor, page};
  const picker = switches.length > 1 || switchId ? `<select id="run-switch" aria-label="Switch">
    <option value="">${e(tr('Tüm switch’ler'))}</option>
    ${switches.map(s => `<option value="${s.id}" ${s.id === switchId ? 'selected' : ''}>${e(s.asset_code)}</option>`).join('')}</select>` : '';
  const entries = runs.map(r => `<a href="${e(resultsLink({...scope, run:r.id}))}" ${r.id === selected ? 'aria-current="true"' : ''}>
    <span><time datetime="${e(r.collected_at)}">${stamp.format(new Date(r.collected_at))}</time><b class="mono">#${r.id}</b></span>
    <small>${e(r.switch_code)} · ${r.endpoint_count} MAC</small></a>`).join('');
  const newer = page > 1 ? `<a class="text-link" href="${e(resultsLink({...scope,page:page-1}))}">← ${e(tr('Daha yeni'))}</a>` : '<span></span>';
  const older = page < pages ? `<a class="text-link" href="${e(resultsLink({...scope,page:page+1}))}">${e(tr('Daha eski'))} →</a>` : '<span></span>';
  return `<section class="panel run-history">
    <div class="panel-heading"><h2>${e(tr('Tarama geçmişi'))}</h2><span class="badge">${total}</span></div>${picker}
    <nav aria-label="${e(tr('Tarama geçmişi'))}">${entries}</nav>
    ${pages > 1 ? `<footer>${newer}<span>${page} / ${pages}</span>${older}</footer>` : ''}</section>`;
}

// IE3300 laboratuvarındaki ön panel adını kayıtlı port numarasına ekler.
function portLabel(run, number) {
  if (run.switch_model === 'IE-3300-8U2X' && number <= 10) return (number <= 2 ? 'Te1/' : 'Gi1/') + number;
  return String(number).padStart(2, '0');
}

// Port kontrolü yalnızca sorumluya ve hedefte etkinleştirilmişse gösterilir; yetkiyi sunucu ayrıca denetler.
let control = null;

// Son başarılı işleme göre portun kapatılmış olup olmadığını ve kimin yaptığını özetler.
function lastAction(number) {
  const last = control?.actions.find(a => a.port_number === number && a.status === 'ok');
  if (!last) return '';
  const text = last.action === 'disable' ? tr('PortAtlas’tan kapatıldı') : tr('PortAtlas’tan açıldı');
  return `<small class="port-admin-last port-admin-${e(last.action)}">${e(text)} · ${e(last.actor_name)} · ${stamp.format(new Date(last.created_at))}</small>`;
}

// Uplink portlarında yalnızca açma sunulur; kapatma sunucuda da reddedilir.
function adminButtons(run, p) {
  const label = `${run.switch_code} / ${portLabel(run, p.port_number)}`;
  const last = control.actions.find(a => a.port_number === p.port_number && a.status === 'ok');
  const disabledByUs = last?.action === 'disable';
  const attrs = enable => `data-action="port-admin" data-switch="${run.switch_id}" data-port="${p.port_number}" data-enable="${enable}" data-label="${e(label)}"`;
  const off = control.uplinks.has(p.port_number) ? '' : `<button class="button port-off" ${attrs(false)}>${e(tr('Kapat'))}</button>`;
  // Açma yalnızca PortAtlas'tan kapatılmış veya bağlantısı düşük görünen portta sunulur.
  const on = disabledByUs || p.oper_status === 'down' ? `<button class="button" ${attrs(true)}>${e(tr('Aç'))}</button>` : '';
  return `<div class="scan-actions">${disabledByUs ? '' : off}${on}</div>`;
}

// Bir porttaki tüm MAC adreslerini kendi IP ve LLDP bilgileriyle aynı satırda tutar.
function portRows(run, p) {
  const state = p.oper_status || 'missing';
  const name = portLabel(run, p.port_number);
  const uplink = p.uplink ? '<small class="run-uplink">Uplink</small>' : '';
  const observations = p.endpoints.length ? p.endpoints : [null];
  const first = `<td rowspan="${observations.length}"><a class="record-link mono" href="#health?switch=${run.switch_id}&port=${p.port_number}">${e(name)} ↗</a>${p.health?.delta?.fcs!=null?`<small>Δ FCS +${p.health.delta.fcs}</small>`:''}${uplink}</td>
    <td rowspan="${observations.length}"><span class="run-state run-${e(state)}">${e(states[state])}</span>${lastAction(p.port_number)}</td>`;
  const admin = control ? `<td rowspan="${observations.length}">${adminButtons(run, p)}</td>` : '';
  return observations.map((item, i) => {
    const devices = item?.current_devices.map(d => `<a class="record-link" href="#device/${d.id}">${e(d.asset_code)}<small>${e(d.name)}</small></a>`).join('') || '';
    return `<tr>${i === 0 ? first : ''}<td class="mono">${e(item?.mac || '—')}</td><td class="mono">${e(item?.ip || '—')}</td>
      <td class="run-name">${e(item?.lldp_name || '—')}</td><td class="run-name">${devices || '—'}</td>${i === 0 ? admin : ''}</tr>`;
  }).join('');
}

// Portları duruma ve arama metnine göre süzer, tek porta ait MAC kayıtlarını birlikte gösterir.
function matchesPort(run, p, state, query) {
  if (state !== 'all' && (p.oper_status || 'missing') !== state) return false;
  if (!query) return true;
  const terms = [portLabel(run, p.port_number), String(p.port_number).padStart(2,'0'), p.uplink ? 'uplink' : ''];
  for (const item of p.endpoints) {
    terms.push(item.mac, item.ip, item.lldp_name, ...item.current_devices.flatMap(d => [d.asset_code,d.name]));
  }
  return terms.some(value => value && value.toLowerCase().includes(query));
}

// Seçili taramanın birden çok cihaz içeren ve MAC öğrenilmemiş portlarını da gösterir.
function portTable(run, state = 'all', query = '') {
  const ports = run.ports.filter(p => matchesPort(run, p, state, query));
  if (!ports.length) return empty(tr('Bu filtreye uyan port yok.'));
  const headers = ['Port', tr('Durum'), 'MAC', 'IP', tr('LLDP adı'), tr('Güncel envanter')];
  if (control) headers.push(tr('Port kontrolü'));
  return table(headers, ports.map(p => portRows(run, p)).join(''));
}

// Anlık görüntünün zamanını, kaynağını ve port sayılarını gösterir.
function detailPanel(run) {
  const counts = {all:run.ports.length, up:0, down:0, unknown:0, missing:0};
  for (const p of run.ports) counts[p.oper_status || 'missing']++;
  const filters = Object.entries(counts).filter(([,n]) => n).map(([state,n]) =>
    `<button type="button" data-status="${state}" aria-pressed="${state === 'all'}">${e(state === 'all' ? tr('Tümü') : states[state])} <b>${n}</b></button>`).join('');
  return `<section class="panel run-detail">
    <div class="panel-heading"><div><p class="eyebrow">${e(tr('Tarama'))} #${run.id} · ${e(labels[run.source])}</p>
    <h2><a class="record-link" href="#switch/${run.switch_id}">${e(run.switch_code)}</a></h2>
    <p class="run-time">${stamp.format(new Date(run.collected_at))} · ${e(tr('İstanbul saati'))}</p></div>
    <div class="run-totals"><strong>${run.ports.length}</strong> ${e(tr('Port'))} <strong>${run.endpoint_count}</strong> MAC</div></div>
    <div class="run-tools"><div role="group" aria-label="${e(tr('Port durumu'))}">${filters}</div>
    <input type="search" id="run-search" aria-label="${e(tr('Portlarda ara'))}" placeholder="${e(tr('Port, MAC, IP veya cihaz ara'))}"></div>
    <div id="run-table">${portTable(run)}</div>
    <p class="panel-note">${e(tr('Çizgi (—) o alanda veri olmadığını gösterir. Güncel envanter, gözlenen MAC adresinin bugünkü kaydıdır.'))}</p>
    ${control ? `<p class="panel-note">${e(tr('Port kontrolü switch’e anlık komut gönderir; yukarıdaki durum seçili taramadaki gözlemdir. Güncel durumu görmek için yeniden tarayın.'))}</p>` : ''}
  </section>`;
}

// Arama ve filtreler tarayıcıda çalışır, sunucuya yeni tarama isteği göndermez.
function bindResults(run) {
  document.querySelector('#run-switch')?.addEventListener('change', event => {
    location.hash = resultsLink({switch_id:event.target.value});
  });
  if (!run) return;
  const search = document.querySelector('#run-search');
  const buttons = document.querySelectorAll('.run-tools button');
  let state = 'all';
  // Filtre değiştiğinde yalnızca port tablosunu günceller.
  const update = () => {
    document.querySelector('#run-table').innerHTML = portTable(run, state, search.value.trim().toLowerCase());
  };
  search.addEventListener('input', update);
  buttons.forEach(button => button.addEventListener('click', () => {
    state = button.dataset.status;
    buttons.forEach(b => b.setAttribute('aria-pressed', String(b === button)));
    update();
  }));
}

// Varsayılan olarak son taramayı, seçim yapılmışsa ilgili geçmiş kaydını açar.
export async function renderRunHistory(params) {
  const query = new URLSearchParams();
  for (const field of ['switch_id','anchor','page']) {
    if (/^[1-9]\d*$/.test(params.get(field))) query.set(field, params.get(field));
  }
  const history = await api('/discovery/runs' + (query.size ? '?' + query : ''));
  const switchId = Number(query.get('switch_id'));
  const selected = Number(params.get('run')) || history.runs[0]?.id;
  const run = selected && history.runs.some(r => r.id === selected) ? await api('/discovery/runs/' + selected) : null;
  control = null;
  if (run && session?.role === 'manager') {
    const targets = await api('/discovery/targets');
    const target = targets.find(t => t.switch_id === run.switch_id && t.port_control && t.switch_active);
    if (target) control = {uplinks: new Set(target.uplink_ports), actions: await api(`/discovery/targets/${run.switch_id}/port-actions`)};
  }
  const latest = resultsLink({switch_id:switchId});
  const actions = `<div class="heading-actions"><a href="#discovery" class="button">← ${e(tr('Keşif'))}</a>
    <a class="button primary" href="${e(latest)}" ${location.hash === latest ? 'data-action="retry"' : ''}>${e(tr('Son taramayı göster'))}</a></div>`;
  const title = heading(tr('Tarama sonuçları'), tr('Geçmişten bir tarama seçerek o anda her portta görülen cihazları inceleyin.'), actions);
  const detail = run ? detailPanel(run) : empty(history.total ? tr('Tarama sonucu bulunamadı.') : tr('Henüz kayıtlı tarama yok.'));
  return {html: title + `<div class="run-layout">${historyPanel(history, switchId, selected)}${detail}</div>`, after: () => bindResults(run)};
}
