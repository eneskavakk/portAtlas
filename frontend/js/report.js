// Rapor çıktıları: Excel uyumlu CSV dosyaları ve yalnızca baskıda görünen A4 rapor.
import { t as tr, msg, language } from './i18n.js?v=discovery-1';
import { e, labels, date } from './ui.js?v=discovery-1';

const statuses = ['open', 'investigating', 'waiting', 'resolved', 'cancelled'];
const port = number => String(number).padStart(2, '0');
const incidentCode = id => `ARZ-${String(id).padStart(3, '0')}`;
// Excel'in tarih olarak tanıyıp sıralayabildiği YYYY-AA-GG SS:DD biçimi; saat dilimi ekranla aynıdır.
const stamp = value => value ? new Intl.DateTimeFormat('sv-SE', {dateStyle: 'short', timeStyle: 'short', timeZone: 'Europe/Istanbul'}).format(new Date(value)) : '';
const today = () => stamp(new Date()).slice(0, 10);

// Switch ve port sırası, sahada rafa bakarak kontrol etmeyi kolaylaştırır.
export const byPort = list => [...list].sort((a, b) => a.switch_code.localeCompare(b.switch_code, 'tr', {numeric: true}) || a.port_number - b.port_number);
// Önce süren işler, sonra kapananlar; aynı durumda en yeni kayıt üsttedir.
const byStatus = list => [...list].sort((a, b) => statuses.indexOf(a.status) - statuses.indexOf(b.status) || b.id - a.id);

// İlk satır sütun başlığıdır. Formül gibi başlayan değerler etkisizleştirilir; BOM Türkçe karakterleri korur.
export function csv(headers, records) {
  const cell = value => '"' + String(value ?? '').replace(/^(?=\s*[=+@\-\t\r])/, "'").replaceAll('"', '""') + '"';
  return '\uFEFF' + [headers, ...records].map(r => r.map(cell).join(';')).join('\r\n') + '\r\n';
}

export const connectionCsv = list => csv(
  ['Switch', 'Port', tr('Makine'), tr('Cihaz adı'), tr('Konum'), tr('Arayüz'), 'IP', 'MAC', tr('Kablo'), tr('Doğrulama'), tr('Son kontrol'), tr('Kontrol eden'), tr('Bağlantı tarihi')],
  byPort(list).map(c => [c.switch_code, c.port_number, c.asset_code, c.device_name, c.location_name, c.interface_name, c.interface_ip, c.interface_mac,
    c.cable_label, labels[c.verification], stamp(c.verified_at), c.verifier, stamp(c.started_at)]));

export const incidentCsv = list => csv(
  [tr('Arıza no'), tr('Başlık'), tr('Makine'), tr('Cihaz adı'), tr('Konum'), tr('Öncelik'), tr('Durum'), tr('Sorumlu'), tr('Bildiren'), tr('Açılış'), tr('Çözüm tarihi'), tr('Çözüm açıklaması')],
  byStatus(list).map(n => [incidentCode(n.id), n.title, n.asset_code, n.device_name, n.location_name, labels[n.priority], labels[n.status],
    n.assignee_name, n.reporter_name, stamp(n.created_at), stamp(n.resolved_at), n.resolution]));

// Dosya adındaki gün, art arda indirilen raporların karışmasını önler.
export function download(kind, content) {
  const names = language === 'en' ? {connections: 'connection-inventory', incidents: 'incidents'} : {connections: 'baglanti-envanteri', incidents: 'arizalar'};
  const url = URL.createObjectURL(new Blob([content], {type: 'text/csv;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url; link.download = `portatlas-${names[kind]}-${today()}.csv`; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// PDF olarak kaydederken önerilen dosya adı sayfa başlığından gelir; iletişim kutusu kapanınca başlık geri alınır.
export function printReport() {
  const title = document.title;
  window.addEventListener('afterprint', () => { document.title = title; }, {once: true});
  document.title = `${language === 'en' ? 'PortAtlas-Report' : 'PortAtlas-Rapor'}-${today()}`;
  window.print();
}

const state = value => `<span class="print-state ${e(value)}">${e(labels[value])}</span>`;
const grid = (kind, headers, body) => `<table class="print-table ${kind}"><thead><tr>${headers.map(h => `<th scope="col">${e(h)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table>`;

// Baskı belgesi ekrandaki panelden ayrıdır; Ctrl+P de aynı çıktıyı verir.
export function printDocument(connections, incidents, userName) {
  const count = (list, field, value) => list.filter(r => r[field] === value).length;
  const active = incidents.filter(n => !['resolved', 'cancelled'].includes(n.status)).length;
  const tiles = [[connections.length, tr('Kayıtlı bağlantı')], [count(connections, 'verification', 'verified'), labels.verified],
    [count(connections, 'verification', 'pending'), labels.pending], [count(connections, 'verification', 'mismatch'), labels.mismatch], [active, tr('Süren arıza')]];
  const connectionRows = byPort(connections).map(c => `<tr><td class="mono">${e(c.switch_code)} / ${port(c.port_number)}</td><td><b>${e(c.asset_code)}</b><small>${e(c.device_name)}</small></td>
    <td>${e(c.location_name)}</td><td>${e(c.interface_name)}</td><td class="mono">${e(c.cable_label)}</td><td>${state(c.verification)}</td>
    <td>${c.verified_at ? `${e(date(c.verified_at))}<small>${e(c.verifier)}</small>` : '—'}</td></tr>`).join('');
  const incidentRows = byStatus(incidents).map(n => `<tr><td class="mono">${incidentCode(n.id)}</td><td><b>${e(n.title)}</b></td><td><b>${e(n.asset_code)}</b><small>${e(n.device_name)}</small></td>
    <td>${e(labels[n.priority])}</td><td>${state(n.status)}</td><td>${e(n.assignee_name || '—')}</td><td>${e(date(n.created_at))}</td></tr>`).join('');
  return msg`<article class="print-report"><header><img src="/static/assets/portatlas-logo.png" alt="PortAtlas"><div><h1>Bağlantı ve arıza raporu</h1><p>Kapsam: Tüm tesisler</p></div>
    <dl><dt>Rapor tarihi</dt><dd>${e(date(new Date().toISOString()))}</dd><dt>Hazırlayan</dt><dd>${e(userName)}</dd></dl></header>
    <div class="print-tiles">${tiles.map(([n, label]) => `<div><strong>${n}</strong><span>${e(label)}</span></div>`).join('')}</div>
    <h2>Güncel bağlantı envanteri</h2>${connections.length ? grid('connections', ['Switch / Port', tr('Makine'), tr('Konum'), tr('Arayüz'), tr('Kablo'), tr('Doğrulama'), tr('Son kontrol')], connectionRows) : `<p>${tr('Bağlantı kaydı yok.')}</p>`}
    <h2>Arıza kayıtları</h2><p class="print-counts">${statuses.map(s => `${e(labels[s])}: <b>${count(incidents, 'status', s)}</b>`).join(' &nbsp;·&nbsp; ')}</p>
    ${incidents.length ? grid('incidents', [tr('Arıza no'), tr('Başlık'), tr('Makine'), tr('Öncelik'), tr('Durum'), tr('Sorumlu'), tr('Açılış')], incidentRows) : `<p>${tr('Arıza kaydı yok.')}</p>`}</article>`;
}
