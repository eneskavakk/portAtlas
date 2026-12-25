// PortAtlas'a Sor paneli: her ekrandan açılır. Sohbet yalnızca bellekte tutulur, oturum kapanınca silinir.
import { language } from './i18n.js?v=discovery-1';
import { api, session } from './api.js?v=discovery-1';
import { e, date } from './ui.js?v=discovery-1';

const t = (tr, en) => language === 'en' ? en : tr;
const examples = language === 'en'
  ? ['What changed recently?', 'Where is CNC-014 connected?', 'What needs attention?', 'Which ports are free?']
  : ['Son değişiklikler neler?', 'CNC-014 nereye bağlı?', 'Neye dikkat etmeliyim?', 'Boş portlar hangileri?'];
let owner = null, messages = [], context = null, open = false, busy = false;

// Yalnızca uygulamanın kendi ekranlarına bağlantı verilir.
const safeLink = link => /^#[\w/?=&-]+$/.test(link || '') ? link : '';

export function reply(m) {
  const rows = m.rows.map(r => {
    const link = safeLink(r.link), title = `<strong>${e(r.title)}</strong>`;
    return `<li>${link ? `<a href="${link}">${title}</a>` : title}${r.detail ? `<span>${e(r.detail)}</span>` : ''}${r.time ? `<small>${date(r.time)}</small>` : ''}</li>`;
  }).join('');
  const link = safeLink(m.link);
  return `${m.understood ? `<small class="chat-understood">${t('Anladığım','Understood')}: ${e(m.understood)}</small>` : ''}<p>${e(m.text)}</p>${rows ? `<ul>${rows}</ul>` : ''}
    ${m.total > m.rows.length ? `<small>${m.total} ${t('kaydın ilk','records, showing the first')} ${m.rows.length} ${t('tanesi gösteriliyor.','')}</small>` : ''}
    ${link ? `<a class="text-link" href="${link}">${t('İlgili ekranı aç','Open related screen')} ↗</a>` : ''}
    ${m.ai === false ? `<small>${t('Yapay zekâ yanıt vermedi, soru anahtar sözcüklerle yorumlandı.','The AI did not answer; keywords were used to interpret the question.')}</small>` : ''}`;
}

function draw() {
  const box = document.querySelector('#chat');
  if (!box) return;
  box.querySelector('.chat-toggle').setAttribute('aria-expanded', String(open));
  box.querySelector('.chat-panel').hidden = !open;
  box.querySelector('.chat-log').innerHTML = `<div class="chat-bot"><p>${t('Kayıtlar hakkında soru sorun. Cevaplar veritabanından okunur; ben hiçbir kaydı değiştiremem.','Ask about the records. Answers are read from the database; I cannot change any record.')}</p></div>`
    + (messages.length ? '' : `<div class="chat-examples">${examples.map(x => `<button type="button" data-ask="${e(x)}">${e(x)}</button>`).join('')}</div>`)
    + messages.map(m => m.question ? `<div class="chat-user">${e(m.question)}</div>` : m.error ? `<div class="chat-bot chat-error"><p>${e(m.error)}</p></div>` : `<div class="chat-bot">${reply(m)}</div>`).join('')
    + (busy ? `<div class="chat-bot chat-wait"><p>${t('Bakıyorum…','Looking…')}</p></div>` : '');
  box.querySelector('[type=submit]').disabled = busy;
  // Yeni cevabın başı görünür kalır; uzun listede en alta atlanmaz.
  const log = box.querySelector('.chat-log'), last = log.querySelectorAll('.chat-user');
  if (last.length) log.scrollTop = last[last.length - 1].offsetTop - 12;
}

async function ask(question) {
  question = question.trim();
  if (question.length < 2 || busy) return;
  const asker = session?.id;
  busy = true; messages.push({question}); draw();
  let result;
  try { result = await api('/assistant', {method: 'POST', body: {question, language, context}}); }
  catch (error) { result = {error: error.message}; }
  // Beklerken oturum değiştiyse cevap yeni kullanıcıya gösterilmez.
  if (session?.id !== asker) return;
  busy = false;
  if (!result.error) context = result.context;
  messages.push(result); messages = messages.slice(-40); draw();
}

function toggle(value) {
  open = value; draw();
  document.querySelector(open ? '#chat input' : '#chat .chat-toggle').focus();
}

// Uygulama iskeleti kurulunca eklenir; ekran değişimleri paneli etkilemez.
export function mountChat() {
  if (owner !== session.id) { owner = session.id; messages = []; context = null; open = false; busy = false; }
  const box = document.createElement('section');
  box.id = 'chat'; box.setAttribute('aria-label', t('PortAtlas’a sor','Ask PortAtlas'));
  box.innerHTML = `<div class="chat-panel" id="chat-panel" hidden><header><strong>${t('PortAtlas’a sor','Ask PortAtlas')}</strong><div><button type="button" data-clear>${t('Temizle','Clear')}</button><button type="button" data-hide aria-label="${t('Sohbeti kapat','Close chat')}">×</button></div></header>
    <div class="chat-log" role="log" aria-live="polite"></div><form><input name="question" maxlength="300" autocomplete="off" aria-label="${t('Sorunuz','Your question')}" placeholder="${t('Örn. CNC-014 bu hafta taşındı mı?','E.g. was CNC-014 moved this week?')}"><button class="button primary" type="submit">${t('Sor','Ask')}</button></form></div>
    <button type="button" class="chat-toggle" aria-controls="chat-panel" aria-expanded="false">${t('PortAtlas’a sor','Ask PortAtlas')}</button>`;
  document.querySelector('.app-shell').append(box);
  box.addEventListener('click', event => {
    const example = event.target.closest('[data-ask]');
    if (example) ask(example.dataset.ask);
    else if (event.target.closest('.chat-toggle')) toggle(!open);
    else if (event.target.closest('[data-hide]')) toggle(false);
    else if (event.target.closest('[data-clear]') && !busy) { messages = []; context = null; draw(); }
  });
  box.addEventListener('keydown', event => { if (event.key === 'Escape' && open) toggle(false); });
  box.querySelector('form').addEventListener('submit', event => {
    event.preventDefault();
    const field = event.target.elements.question;
    if (busy || field.value.trim().length < 2) return;
    ask(field.value); field.value = '';
  });
  draw();
}
