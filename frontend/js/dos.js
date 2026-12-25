// DoS tespiti ekranı: alarmlar, portların son trafik hızı ve seçilen portun geçmişi. Ekran tarama başlatmaz.
import { language, locale } from './i18n.js?v=discovery-1';
import { api, session } from './api.js?v=discovery-1';
import { e, date, empty, heading, table, modal, select, textarea, toast } from './ui.js?v=discovery-1';

const t = (tr, en) => language === 'en' ? en : tr;
export const dosTitle = t('DoS tespiti','DoS detection');
let refresh = async () => {};
export function configureDos(config) { refresh = config.refresh; }
let alerts = [];
let timer;
const pending = new Set();   // Yorumu hazırlanan alarmlar; ekran yenilense de düğme bekleme durumunu korur.

const states = {
  missing: t('Sayaç yok','No counters'), baseline: t('İlk ölçüm','First sample'), short: t('Aralık çok kısa','Interval too short'),
  reset: t('Yeni seri','New series'), learning: t('Normali öğreniyor','Learning normal'), normal: t('Normal','Normal'),
  watch: t('Artış izleniyor','Rise being watched'), alert: t('Alarm','Alert'),
};
const tone = {normal: 'stable', watch: 'watch', alert: 'critical'};
const kinds = {
  flood: t('Paket seli (flood)','Packet flood'), broadcast: t('Broadcast fırtınası','Broadcast storm'),
  saturation: t('Hat doluluğu','Link saturation'), surge: t('Olağandışı trafik artışı','Unusual traffic surge'),
};
const roles = {source: t('Olası kaynak','Possible source'), target: t('Olası hedef','Possible target')};
const decisions = {attack: t('Saldırı şüphesi','Suspected attack'), expected: t('Beklenen trafik','Expected traffic'), false_alarm: t('Yanlış alarm','False alarm')};
const number = (n, digits = 0) => n == null ? '—' : n.toLocaleString(locale(), {maximumFractionDigits: digits});
const state = value => `<span class="net-state ns-${tone[value] || 'missing'}">${e(states[value] || value)}</span>`;
const isManager = () => session?.role === 'manager';
const portName = (code, n) => `${code} / Port ${n}`;

// Alarmın hangi ölçüte takıldığını birimiyle açıklar.
function signalText(s) {
  const unit = s.metric.endsWith('mbps') ? 'Mbps' : t('paket/sn','packets/s');
  return `${kinds[s.kind]}: ${number(s.value, 1)} ${unit} · ${t('eşik','threshold')} ${number(s.limit, 1)}`;
}

// Model çıktısı güvenilmeyen metindir: her zaman kaçırılır ve kaynağı açıkça yazılır.
function adviceView(a) {
  const advice = a.advice?.[language];
  if (!advice) return '';
  const list = items => `<ul>${items.map(x => `<li>${e(x)}</li>`).join('')}</ul>`;
  return `<section class="dos-advice"><h4>${t('Yapay zekâ yorumu','AI explanation')} <small>${t('Hatalı olabilir, sahada doğrulayın','May be wrong, verify on site')}</small></h4><p><strong>${e(advice.measured)}</strong></p>${advice.related ? `<p>${e(advice.related)}</p>` : ''}
    <div><div><strong>${t('Olası nedenler','Possible causes')}</strong>${list(advice.causes)}</div><div><strong>${t('Ne kontrol edilmeli','What to check')}</strong><ol>${advice.checks.map(x => `<li>${e(x)}</li>`).join('')}</ol></div></div>
    <small class="muted">${e(advice.model)} · Ollama · ${date(advice.created_at)}</small></section>`;
}

function adviceButton(a) {
  const busy = pending.has(a.id);
  return `<button class="button" data-action="dos-explain" data-id="${a.id}" ${busy ? 'disabled' : ''}>${busy ? t('Yorumlanıyor…','Explaining…') : a.advice?.[language] ? t('Yeniden açıkla','Explain again') : t('Yapay zekâ ile açıkla','Explain with AI')}</button>`;
}

function alertCard(a) {
  const device = a.device_id ? `<a class="record-link" href="#device/${a.device_id}">${e(a.device_code)}</a> · ${e(a.device_name)}` : t('Bu portta kayıtlı cihaz yok','No device recorded on this port');
  const actions = `<div class="dos-actions">${adviceButton(a)}${isManager() ? `<button class="button primary" data-action="dos-decide" data-id="${a.id}">${t('Karar ver','Decide')}</button>${a.can_disable
    ? `<button class="button dos-stop" data-action="port-admin" data-switch="${a.switch_id}" data-port="${a.port_number}" data-label="${e(portName(a.switch_code, a.port_number))}" data-enable="false">${t('Portu kapat','Shut port down')}</button>` : ''}` : ''}</div>`;
  return `<article class="dos-alert dos-${e(a.severity)}"><div><p class="dos-tags"><span class="net-state ns-${a.severity === 'critical' ? 'critical' : 'warning'}">${a.severity === 'critical' ? t('Kritik','Critical') : t('Uyarı','Warning')}</span><span class="net-state">${e(roles[a.role])}</span><span class="net-state">${a.active ? t('Sürüyor','Ongoing') : t('Şu an sürmüyor','Not seen now')}</span></p>
    <h3>${e(kinds[a.kind])} · <a class="record-link" href="#dos?port=${a.port_id}">${e(portName(a.switch_code, a.port_number))}</a></h3>
    <p>${device}${a.zone ? ` · Zone ${e(a.zone)}` : ''}</p>
    <ul>${a.signals.map(s => `<li>${e(signalText(s))}</li>`).join('')}</ul>
    <p class="muted">${t('Başlangıç','Started')}: ${date(a.started_at)} · ${t('Son görülme','Last seen')}: ${date(a.last_seen_at)}${a.macs.length ? ` · MAC: <span class="mono">${a.macs.map(e).join(', ')}</span>` : ''}</p></div>${actions}${adviceView(a)}</article>`;
}

// Tespit yalnızca tarama sırasında yapılır; kapalı veya seyrek tarama açıkça bildirilir.
function scanNotice(switches) {
  const off = switches.filter(s => s.scan_enabled === 0).map(s => s.asset_code);
  const slow = switches.filter(s => s.scan_enabled && s.interval_minutes > 5).map(s => `${s.asset_code} (${s.interval_minutes} ${t('dk','min')})`);
  const lines = [];
  if (off.length) lines.push(`${t('Otomatik tarama kapalı','Automatic scanning is off')}: ${off.join(', ')}. ${t('DoS tespiti yalnızca tarama yapıldığında çalışır.','DoS detection only works when a scan runs.')}`);
  if (slow.length) lines.push(`${t('Tarama aralığı uzun','Long scan interval')}: ${slow.join(', ')}. ${t('Kısa saldırılar ortalamada kaybolabilir; 1 dakika önerilir.','Short attacks can disappear in the average; 1 minute is recommended.')}`);
  return lines.length ? `<div class="dos-notice">${lines.map(l => `<p>${e(l)}</p>`).join('')}<a class="text-link" href="#discovery">${t('Tarama ayarlarını aç','Open scan settings')} ↗</a></div>` : '';
}

// Eksende okunaklı bir üst sınır seçer.
function ceiling(value) {
  if (!(value > 0)) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 2.5, 5, 10].find(k => k * power >= value) * power;
}

const series = [{key: 'rx', name: t('Cihazdan gelen','From device'), short: t('Gelen','In'), css: 'dos-rx'}, {key: 'tx', name: t('Cihaza giden','To device'), short: t('Giden','Out'), css: 'dos-tx'}];
const W = 720, H = 210, L = 62, R = 12, T = 12, B = 26;

// Tek eksenli iki çizgi; hız hesaplanamayan ölçümde çizgi kesilir, sıfır çizilmez.
export function chart(points, metric) {
  const times = points.map(p => Date.parse(p.collected_at));
  const max = ceiling(Math.max(0, ...points.flatMap(p => series.map(s => p.rates?.[`${s.key}_${metric}`] ?? 0))));
  const span = times.at(-1) - times[0] || 1;
  const x = i => L + (times[i] - times[0]) / span * (W - L - R);
  const y = v => H - B - v / max * (H - T - B);
  const grid = [0, .5, 1].map(f => `<line class="dos-grid" x1="${L}" x2="${W - R}" y1="${y(max * f)}" y2="${y(max * f)}"/><text class="dos-axis" x="${L - 8}" y="${y(max * f) + 4}" text-anchor="end">${number(max * f, 2)}</text>`).join('');
  const lines = series.map(s => {
    let path = '', pen = false; const dots = [];
    points.forEach((p, i) => {
      const value = p.rates?.[`${s.key}_${metric}`];
      if (value == null) { pen = false; return; }
      const alone = !pen && points[i + 1]?.rates?.[`${s.key}_${metric}`] == null;
      path += `${pen ? 'L' : 'M'}${x(i).toFixed(1)} ${y(value).toFixed(1)}`; pen = true;
      if (alone) dots.push(`<circle class="dos-dot" cx="${x(i).toFixed(1)}" cy="${y(value).toFixed(1)}" r="4"/>`);
    });
    return `<g class="${s.css}"><path d="${path}"/>${dots.join('')}</g>`;
  }).join('');
  const clock = i => new Intl.DateTimeFormat(locale(), {hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Istanbul'}).format(times[i]);
  const unit = metric === 'mbps' ? 'Mbps' : t('paket/sn','packets/s');
  return `<div class="dos-chart" data-metric="${metric}"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${e(t('Port trafiği','Port traffic'))} (${unit})">${grid}${lines}<line class="dos-cross" y1="${T}" y2="${H - B}" hidden/>
    <text class="dos-axis" x="${L}" y="${H - 6}">${clock(0)}</text><text class="dos-axis" x="${W - R}" y="${H - 6}" text-anchor="end">${clock(points.length - 1)}</text></svg><div class="dos-tip" hidden></div></div>`;
}

function detail(port, points) {
  const traffic = port.traffic, rates = traffic.rates || {}, normal = traffic.normal || {};
  const measured = points.filter(p => p.rates);
  const metric = (label, key, digits) => `<div>${label}<b>${number(rates[key], digits)}</b>${t('normali','normal')}: ${number(normal[key], digits)}</div>`;
  const plots = measured.length < 2 ? empty(t('Grafik için en az iki hız ölçümü gerekir. Yeni taramalar geldikçe oluşur.','The chart needs at least two rate samples. It appears as new scans arrive.'))
    : `<div class="dos-legend">${series.map(s => `<span class="${s.css}"><i></i>${s.name}</span>`).join('')}</div>
      <h3>${t('Paket hızı (paket/sn)','Packet rate (packets/s)')}</h3>${chart(points, 'pps')}
      ${measured.some(p => p.rates.rx_mbps != null) ? `<h3>${t('Bant genişliği (Mbps)','Bandwidth (Mbps)')}</h3>${chart(points, 'mbps')}` : ''}
      <details><summary>${t('Ölçümleri tablo olarak göster','Show samples as a table')}</summary>${table([t('Zaman','Time'), t('Durum','State'), t('Gelen paket/sn','In packets/s'), t('Giden paket/sn','Out packets/s'), t('Gelen Mbps','In Mbps'), t('Giden Mbps','Out Mbps')],
        [...points].reverse().map(p => `<tr><td>${date(p.collected_at)}</td><td>${state(p.state)}</td>${['rx_pps','tx_pps'].map(k => `<td>${number(p.rates?.[k], 1)}</td>`).join('')}${['rx_mbps','tx_mbps'].map(k => `<td>${number(p.rates?.[k], 2)}</td>`).join('')}</tr>`).join(''))}</details>`;
  return `<div class="dos-detail-head"><h2>${e(portName(port.switch_code, port.number))}</h2>${state(traffic.state)}</div><p class="muted">${port.device_id ? e(port.device_code) : t('Kayıtlı cihaz yok','No recorded device')}${port.speed_mbps ? ` · ${number(port.speed_mbps)} Mbps` : ''}${traffic.seconds ? ` · ${t('son aralık','last interval')} ${number(traffic.seconds)} ${t('sn','s')}` : ''}</p>
    <div class="net-metrics dos-metrics">${metric(t('Gelen paket/sn','In packets/s'), 'rx_pps', 0)}${metric(t('Giden paket/sn','Out packets/s'), 'tx_pps', 0)}${metric(t('Gelen Mbps','In Mbps'), 'rx_mbps', 2)}${metric(t('Giden Mbps','Out Mbps'), 'tx_mbps', 2)}</div>${plots}`;
}

export async function renderDos(params = new URLSearchParams()) {
  clearTimeout(timer);
  const data = await api('/dos');
  alerts = data.alerts;
  const codes = Object.fromEntries(data.switches.map(s => [s.id, s.asset_code]));
  const ports = data.ports.map(p => ({...p, switch_code: codes[p.switch_id]}));
  const wanted = Number(params.get('port'));
  // Liste tek switch'i gösterir; seçim yoksa ilk alarmın switch'i açılır.
  const near = ports.filter(p => p.switch_id === Number(params.get('switch')));
  const pool = near.length ? near : ports;
  const chosen = ports.find(p => p.id === wanted) || alerts.map(a => pool.find(p => p.id === a.port_id)).find(Boolean) || pool.find(p => p.traffic.rates) || pool[0];
  const listed = ports.filter(p => p.switch_id === chosen?.switch_id);
  const choices = data.switches.filter(s => ports.some(p => p.switch_id === s.id));
  const points = chosen ? await api(`/dos/ports/${chosen.id}`) : [];
  const critical = alerts.filter(a => a.severity === 'critical').length;
  const last = data.switches.map(s => s.collected_at).filter(Boolean).sort((a, b) => Date.parse(a) - Date.parse(b)).at(-1);
  const rows = listed.map(p => `<tr class="${p.id === chosen?.id ? 'dos-chosen' : ''}"><td><a class="record-link" href="#dos?port=${p.id}" ${p.id === chosen?.id ? 'aria-current="true"' : ''}>${e(portName(p.switch_code, p.number))}</a>${p.uplink ? ' · uplink' : ''}</td><td>${p.device_id ? e(p.device_code) : '—'}</td><td>${number(p.traffic.rates?.rx_pps)}</td><td>${number(p.traffic.rates?.tx_pps)}</td><td>${state(p.traffic.state)}</td></tr>`).join('');
  const closed = data.closed.map(a => `<tr><td>#${a.id}</td><td>${e(portName(a.switch_code, a.port_number))}</td><td>${e(kinds[a.kind])}</td><td>${e(decisions[a.decision])}${a.incident_id ? ` · <a class="record-link" href="#incident/${a.incident_id}">${t('Arıza','Incident')} ↗</a>` : ''}</td><td>${e(a.decision_reason)}</td><td>${e(a.decided_by_name)}<br><small>${date(a.decided_at)}</small></td></tr>`).join('');
  const html = heading(dosTitle, t('Switch port sayaçlarından aşırı trafik belirtilerini bulur.','Finds signs of excessive traffic in switch port counters.'))
    + scanNotice(data.switches)
    + `<section class="panel"><div class="net-summary"><b>${alerts.length}</b>${t('açık alarm','open alerts')}<b>${critical}</b>${t('kritik','critical')}<b>${ports.length}</b>${t('izlenen port','monitored ports')}<span class="dos-last">${t('Son ölçüm','Last sample')}: ${last ? date(last) : '—'}</span></div>
      ${alerts.length ? alerts.map(alertCard).join('') : empty(t('Açık DoS alarmı yok.','No open DoS alerts.'))}</section>
    <div class="dos-split"><section class="panel"><div class="panel-heading"><h2>${t('Port trafiği','Port traffic')}</h2>${choices.length > 1 ? `<select id="dos-switch" aria-label="${t('Switch seçin','Select switch')}">${choices.map(s => {
      const n = alerts.filter(a => a.switch_id === s.id).length;
      return `<option value="${s.id}" ${s.id === chosen.switch_id ? 'selected' : ''}>${e(s.asset_code)}${n ? ` · ${n} ${t('alarm','alerts')}` : ''}</option>`;
    }).join('')}</select>` : ''}</div>${ports.length ? table(['Port', t('Cihaz','Device'), t('Gelen paket/sn','In packets/s'), t('Giden paket/sn','Out packets/s'), t('Durum','State')], rows) : empty(t('Henüz ölçüm yok. Keşif ekranından bir switch tarayın.','No samples yet. Scan a switch from Discovery.'))}</section>
    <section class="panel dos-detail">${chosen ? detail(chosen, points) : empty(t('Port seçilmedi.','No port selected.'))}</section></div>
    ${closed ? `<section class="panel"><div class="panel-heading"><h2>${t('Karar verilen alarmlar','Decided alerts')}</h2></div>${table([t('Alarm','Alert'), 'Port', t('Belirti','Sign'), t('Karar','Decision'), t('Gerekçe','Reason'), t('Karar veren','Decided by')], closed)}</section>` : ''}
    <div class="info-line"><span>i</span>${t('Paket içeriği incelenmez. Alarm saldırının kanıtı değildir; büyük bir yedekleme de alarm verebilir. Hızlar iki tarama arasındaki ortalamadır.','Packet contents are not inspected. An alert is not proof of an attack; a large backup can also raise one. Rates are averages between two scans.')}</div>`;
  return {html, after: () => { document.querySelector('#dos-switch')?.addEventListener('change', event => { location.hash = `#dos?switch=${event.target.value}`; }); bindCharts(points); watch(JSON.stringify(data)); }};
}

// İmlece en yakın ölçümü çizgi ve kısa bilgi kutusuyla gösterir.
function bindCharts(points) {
  document.querySelectorAll('.dos-chart').forEach(box => {
    const svg = box.querySelector('svg'), cross = box.querySelector('.dos-cross'), tip = box.querySelector('.dos-tip'), metric = box.dataset.metric;
    const times = points.map(p => Date.parse(p.collected_at)), span = times.at(-1) - times[0] || 1;
    const hide = () => { tip.hidden = true; cross.setAttribute('hidden', ''); };
    svg.addEventListener('pointermove', event => {
      const rect = svg.getBoundingClientRect(), at = times[0] + ((event.clientX - rect.left) / rect.width * W - L) / (W - L - R) * span;
      const i = times.reduce((best, time, k) => Math.abs(time - at) < Math.abs(times[best] - at) ? k : best, 0);
      const px = L + (times[i] - times[0]) / span * (W - L - R);
      cross.setAttribute('x1', px); cross.setAttribute('x2', px); cross.removeAttribute('hidden');
      tip.innerHTML = `<strong>${date(points[i].collected_at)}</strong>${series.map(s => `<span class="${s.css}"><i></i>${s.short}: ${number(points[i].rates?.[`${s.key}_${metric}`], 2)}</span>`).join('')}`;
      tip.hidden = false;
      tip.style.left = `${Math.min(Math.max(px / W * rect.width - tip.offsetWidth / 2, 0), rect.width - tip.offsetWidth)}px`;
    });
    svg.addEventListener('pointerleave', hide);
  });
}

// Ekran açıkken yeni tarama gelirse görünüm yenilenir; form açıkken veya veri aynıysa dokunulmaz.
function watch(shown) {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    if (!location.hash.startsWith('#dos') || !session) return;
    try {
      if (!document.hidden && !document.querySelector('#modal').open && JSON.stringify(await api('/dos')) !== shown
          && location.hash.startsWith('#dos') && !document.querySelector('#modal').open) return refresh();
    } catch { /* Geçici ağ hatasında ekrandaki son veri kalır, bir sonraki turda yeniden denenir. */ }
    watch(shown);
  }, 15000);
}

function decide(target) {
  const a = alerts.find(x => x.id === Number(target.dataset.id));
  if (!a) return;
  modal(t('Alarm kararı','Alert decision'), `<div class="full discovery-summary"><p><strong>${e(portName(a.switch_code, a.port_number))}</strong> · ${e(kinds[a.kind])}</p><p class="muted">${t('Saldırı şüphesi yüksek öncelikli arıza kaydı açar. Beklenen trafik, bu bağlantıda görülen seviyeyi normal kabul eder. Karar portu kapatmaz.','Suspected attack opens a high-priority incident. Expected traffic accepts the observed level on this connection. The decision does not shut the port down.')}</p></div>`
    + select('decision', t('Karar','Decision'), Object.entries(decisions)) + textarea('reason', t('Gerekçe','Reason'), '', 'required minlength="3"'), async form => {
    const result = await api(`/dos/alerts/${a.id}/decision`, {method: 'POST', body: {decision: form.decision, reason: form.reason, version: a.version}});
    toast(result.incident_id ? t('Karar kaydedildi, arıza kaydı açıldı.','Decision saved and incident opened.') : t('Karar kaydedildi.','Decision saved.'));
    await refresh();
  });
}

// Yorum birkaç saniye sürer. Kullanıcı bu arada başka ekrana geçerse o ekran yenilenmez.
async function explain(target) {
  const id = Number(target.dataset.id);
  if (pending.has(id)) return;
  pending.add(id);
  target.disabled = true; target.textContent = t('Yorumlanıyor…','Explaining…');
  try { await api(`/dos/alerts/${id}/advice`, {method: 'POST', body: {language}}); }
  finally {
    pending.delete(id);
    const button = document.querySelector(`[data-action="dos-explain"][data-id="${id}"]`);
    if (button) { button.disabled = false; button.textContent = t('Yapay zekâ ile açıkla','Explain with AI'); }
  }
  if (location.hash.startsWith('#dos') && !document.querySelector('#modal').open) await refresh();
}
export const dosActions = {'dos-decide': decide, 'dos-explain': explain};
