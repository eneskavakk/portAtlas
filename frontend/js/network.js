// Kayıt ve son gözlem ayrı tutulur. Haritayı açmak ağda tarama başlatmaz.
import { language, locale } from './i18n.js?v=discovery-1';
import { api } from './api.js?v=discovery-1';
import { e, date, empty, heading, table, toast } from './ui.js?v=discovery-1';

const t = (tr, en) => language === 'en' ? en : tr;
export const mapTitle = t('Ağ topolojisi','Network topology');
export const healthTitle = t('Kablo ve port sağlığı','Cable and port health');
const states = {
  missing: t('Veri yok','No data'), baseline: t('İlk ölçüm','Baseline'), reset: t('Yeni seri','New series'),
  stable: t('Artış yok','No increase'), changed: t('Bağlantı değişti','Connection changed'),
  partial: t('FCS verisi yok','No FCS data'), watch: t('Hata artışı','Errors rising'),
  discard: t('Paket atımı','Discards'), warning: t('Şüpheli','Warning'), critical: t('Kritik artış','Critical rise')
};
const title = n => String(n).padStart(2, '0');
const alarm = h => ['warning','critical'].includes(h.state);
const status = h => `<span class="net-state ns-${e(h.state)}">${e(states[h.state])}</span>`;
const link = p => ({up:t('Bağlı','Up'),down:t('Bağlantı yok','Down')})[p.oper_status] || t('Bilinmiyor','Unknown');
const delta = n => n == null ? '—' : '+' + n.toLocaleString(locale());
const source = s => !s.collected_at ? t('Tarama yok','No scan') :
  `${s.source === 'file' ? t('Dosya','File') : 'SNMP'} · ${date(s.collected_at)}`;
const attention = p => alarm(p.health) || p.health.state === 'watch' || p.health.state === 'discard';
const route = (s,p) => `#health?switch=${s.id}&port=${p.number}`;
const switchLink = s => `#switch/${s.id}`;
const format = n => n == null ? '—' : n.toLocaleString(locale());
const recorded = p => !!p.connection_id;
const distinct = ports => new Set(ports.filter(p=>p.device_type!=='switch').map(p=>p.device_id).filter(Boolean)).size;
const total = switches => switches.flatMap(s=>s.ports);
const option = (value,text,selected) => `<option value="${e(value)}" ${selected?'selected':''}>${e(text)}</option>`;

function toolbar(switches, id, map) {
  return `<div class="net-tools">
    <select aria-label="Switch" id="net-switch">${option('',t('Tüm switch’ler','All switches'),!id)}
    ${switches.map(s=>option(s.id,s.asset_code,s.id===id)).join('')}</select>
    <input type="search" id="net-search" placeholder="${t('Makine, kablo, IP, MAC veya port','Machine, cable, IP, MAC or port')}" aria-label="${t('Ağda ara','Search network')}">
    <select id="net-filter" aria-label="${t('Görünüm','View')}">
      ${option('all',map?t('Tüm bağlantılar','All links'):t('Tüm portlar','All ports'))}
      ${option('alerts',t('Hata ve atımlar','Errors and discards'))}
      ${option('registered',t('Kayıtlı bağlantılar','Registered links'))}
      ${map?option('observed',t('Son gözlemler','Last observations')):option('active',t('Bağlı portlar','Ports up'))}
    </select>
    ${map?`<div class="net-zoom"><button data-zoom="-1" aria-label="${t('Uzaklaştır','Zoom out')}">−</button><button data-zoom="0" aria-label="${t('Ölçeği sıfırla','Reset zoom')}">100%</button><button data-zoom="1" aria-label="${t('Yakınlaştır','Zoom in')}">+</button></div>`:''}
  </div>`;
}

function matches(s,p,query,filter,map) {
  const observed = p.endpoints.length || p.neighbor || p.uplink;
  if (map && !(recorded(p) || observed || attention(p))) return false;
  if (filter==='alerts' && !attention(p) || filter==='registered' && !recorded(p)
      || filter==='observed' && !observed || filter==='active' && p.oper_status!=='up') return false;
  return !query || [s.asset_code,s.location,p.zone,p.cable_label,p.asset_code,p.device_name,p.mac,p.ip,
    p.neighbor,'port '+title(p.number), ...p.endpoints.flatMap(d=>[d.mac,d.ip,d.lldp_name,d.asset_code])]
    .some(v=>v && v.toLowerCase().includes(query));
}

function branch(s,p,observedOnly) {
  const h = p.health;
  const macs = p.endpoints.map(d=>d.mac);
  const mismatch = !p.uplink && macs.length && p.mac && !macs.includes(p.mac.toUpperCase());
  const single = !p.uplink && p.endpoints.length===1 ? p.endpoints[0] : null;
  const seenElsewhere = single?.registered_port && single.registered_port!==p.id;
  const unknown = !p.uplink && macs.length<=4 && p.endpoints.some(d=>d.match==='unknown');
  const showRecord = recorded(p) && !observedOnly;
  const node = showRecord ? p.asset_code : single?.asset_code || p.neighbor || single?.lldp_name || (p.uplink?'Uplink':macs[0]) || t('Kayıtsız port','Unregistered port');
  const info = showRecord ? [p.interface_name,p.zone,p.criticality==='high'?t('Yüksek kritiklik','High criticality'):null].filter(Boolean).join(' · ')
    : p.uplink ? t('Uplink gözlemi','Observed uplink') : t('Gözlem','Observation');
  const wireText = showRecord ? p.cable_label : p.uplink ? 'Uplink' : t('Gözlem','Observation');
  const warning = alarm(h) ? states[h.state] :
    seenElsewhere ? t('Farklı port','Different port') : unknown ? t('Tanımsız cihaz','Unknown device') :
    mismatch ? t('Farklı MAC','Different MAC') :
    p.oper_status==='down'?t('Bağlantı yok','Down'):attention(p)?states[h.state]:'';
  const observed = p.uplink ? [p.neighbor,macs.length+' MAC'].filter(Boolean).join(' · ') :
    p.endpoints.map(d=>[d.mac,d.ip].filter(Boolean).join(' · ')).join(', ') || p.neighbor;
  return `<div class="net-branch ${showRecord?'':'net-dashed'} ${warning?'net-caution':''}">
    <a class="net-wire" href="${route(s,p)}" title="${e(wireText)} · ${link(p)} · ${states[h.state]}">
      <b>Port ${title(p.number)}</b><span>${e(wireText)}</span></a>
    <div class="net-node" data-zone="${(p.zone_id || 0)%4}">
      <div><a class="mono" href="${showRecord?(p.device_type==='switch'?'#switch/':'#device/')+p.device_id:single?.device_id?'#device/'+single.device_id:route(s,p)}">${e(node)}</a>
      ${warning?`<a href="${route(s,p)}" class="net-warn">${e(warning)}</a>`:''}</div>
      <small>${e(info)} ${p.incidents && showRecord?' · '+p.incidents+' '+t('açık arıza','open incidents'):''}</small>
      ${observed?`<small class="mono" title="${e(observed)}">${e(observed)}</small>`:''}
    </div></div>`;
}

export function diagram(switches, query='', filter='all') {
  return switches.map(s=>{
    const shown = s.ports.filter(p=>matches(s,p,query,filter,true));
    const switchMatch = [s.asset_code,s.name,s.location].some(v=>v?.toLowerCase().includes(query));
    if (!shown.length && (!switchMatch || filter!=='all')) return '';
    const connected = s.ports.filter(recorded);
    const switchesBelow = connected.filter(p=>p.device_type==='switch').length;
    return `<section class="net-tree">
      <div class="net-hub">
        <small>${e(s.location)} · ${s.ports.length} port</small>
        <a href="${switchLink(s)}" class="mono">${e(s.asset_code)}</a>
        <p>${switchesBelow?switchesBelow+' switch · ':''}${distinct(connected)} ${t('makine','machines')} · ${distinct(connected.filter(p=>p.criticality==='high'))} ${t('kritik','critical')}</p>
        <small>${source(s)}</small>
        ${s.last_status==='error'?`<strong>${t('Son tarama başarısız','Last scan failed')}</strong>`:''}
        <a class="net-hub-link" href="#health?switch=${s.id}">${healthTitle} ↗</a>
      </div>
      <div class="net-branches">${shown.map(p=>branch(s,p,filter==='observed')).join('') ||
        empty(t('Kayıtlı bağlantı veya gözlem yok.','No registered links or observations.'))}</div>
    </section>`;
  }).join('') || empty(t('Eşleşme yok.','No matches.'));
}

function bindMap(area) {
  let zoom=1, drag;
  const canvas=area.querySelector('.net-canvas');
  document.querySelectorAll('[data-zoom]').forEach(b=>b.onclick=()=>{
    const step=Number(b.dataset.zoom);
    zoom=step?Math.min(1.6,Math.max(.5,zoom+step*.1)):1;
    canvas.style.zoom=zoom;
    document.querySelector('[data-zoom="0"]').textContent=Math.round(zoom*100)+'%';
  });
  area.onpointerdown=ev=>{
    if(ev.pointerType!=='mouse'||ev.button!==0||ev.target.closest('a')) return;
    drag={x:ev.clientX+area.scrollLeft,y:ev.clientY+area.scrollTop};
    area.setPointerCapture(ev.pointerId);
  };
  area.onpointermove=ev=>{if(drag)area.scrollTo(drag.x-ev.clientX,drag.y-ev.clientY);};
  area.onlostpointercapture=()=>{drag=null;};
}

function portRows(list,chosen) {
  return list.map(({s,p})=>`<button class="net-port" data-pick="${p.id}" aria-pressed="${chosen===p.id}">
    <span><b class="mono">${e(s.asset_code)} / ${title(p.number)}</b>
    <small>${e([p.asset_code,p.cable_label].filter(Boolean).join(' · ') || p.neighbor || (p.uplink?'Uplink':link(p)))}</small></span>
    ${status(p.health)}</button>`).join('') || empty(t('Eşleşme yok.','No matches.'));
}

function timeline(history, p) {
  const recent=[];
  for(const r of history){
    if(r.connection_id!==p.connection_id)break;
    recent.push(r);
    if(['reset','baseline'].includes(r.state))break;
  }
  const values=recent.map(r=>r.delta?.fcs).reverse();
  const peak=Math.max(1,...values.filter(Number.isFinite));
  const flips=recent.slice(1).filter((r,i)=>['up','down'].includes(r.oper_status) &&
    ['up','down'].includes(recent[i].oper_status) && recent[i].oper_status!==r.oper_status).length;
  const chart=values.some(Number.isFinite)?`<div class="net-bars" aria-hidden="true">${values.map((n,i)=>
    `<i title="${date(recent[values.length-1-i].collected_at)} · ${delta(n)}" style="height:${n==null?0:Math.max(3,n/peak*100)}%"></i>`).join('')}</div>`:'';
  const priorAlert = recent.slice(3).some(alarm) ||
      (recent.at(-1)?.state==='baseline' && p.connection_id && history[recent.length]?.connection_id &&
       recent.at(-1).cable_label !== history[recent.length].cable_label && alarm(history[recent.length]));
  const improved = recent.length>=4 && recent.slice(0,3).every(r=>r.state==='stable' && r.received>0 && r.oper_status==='up') &&
      priorAlert;
  return `<h3>${t('FCS artışı','FCS increase')} · ${recent.length} ${t('ölçüm','samples')}</h3>
    <p>${t('Gözlenen bağlantı durum değişimi','Observed link transitions')} · ${flips}</p>${chart}
    ${improved?`<p class="net-notice">${t('Son üç aralıkta trafik var, yeni hata gözlenmedi. Sahada doğrulayın.','Traffic with no new errors over three intervals. Verify on site.')}</p>`:''}
    <details><summary>${t('Port geçmişi','Port history')} (${history.length})</summary>
    ${table([t('Zaman','Time'),t('Kablo','Cable'),'Δ FCS','Δ IN','Δ OUT','Mbps',t('Durum','Status')],history.map(r=>
      `<tr><td>${source(r)}</td><td>${e(r.cable_label||'—')}</td><td>${delta(r.delta?.fcs)}</td><td>${delta(r.delta?.in_errors)}</td><td>${delta(r.delta?.out_errors)}</td><td>${format(r.counters.speed_mbps)}</td><td>${status(r)}</td></tr>`).join(''))}</details>`;
}

export function portView(s,p,history) {
  const h=p.health, d=h.delta||{}, c=h.counters;
  const action=p.incident_id?`<a class="button" href="#incident/${p.incident_id}">${t('Arızaya git','View incident')} #${p.incident_id}</a>`:
    alarm(h)?`<button class="button primary" id="net-incident">${t('Arıza kaydı aç','Open incident')}</button>`:'';
  const metrics=[['FCS / CRC','fcs'],[t('Hizalama','Alignment'),'alignment'],[t('Giriş hatası','Input errors'),'in_errors'],
    [t('Çıkış hatası','Output errors'),'out_errors'],[t('Giriş atımı','In discards'),'in_discards'],[t('Çıkış atımı','Out discards'),'out_discards']];
  return `<header><div><a class="record-link" href="${switchLink(s)}">${e(s.asset_code)}</a>
    <h2>Port ${title(p.number)} · ${e(p.cable_label || (p.uplink?'Uplink':t('Kablo kaydı yok','No cable record')))}</h2></div>${status(h)}</header>
    <p>${p.device_id?`<a class="record-link" href="#${p.device_type==='switch'?'switch':'device'}/${p.device_id}">${e(p.asset_code)}</a> · ${e(p.location)} · `:''}
    ${link(p)} · ${format(c.speed_mbps)} Mbps</p>
    <p>${source(s)}${h.seconds?' · Δ '+format(Math.round(h.seconds))+' '+t('sn','s'):''}
    ${s.last_status==='error'?t(' · Son tarama başarısız',' · Last scan failed'):''}</p>
    ${alarm(h)?`<div class="net-notice"><strong>${t('Fiziksel bağlantı arızası şüphesi','Possible physical link issue')}</strong>
      <p>${t('Kablo, konnektör, port ve cihaz arayüzünü kontrol edin.','Check the cable, connector, port and device interface.')}</p></div>`:''}
    ${action}
    ${h.state==='missing'||h.state==='changed'?`<p class="net-notice">${t('Karşılaştırma için aynı bağlantıda iki sayaç ölçümü gerekir.','Two counter samples on the same link are required.')}</p>`:''}
    <div class="net-metrics">${metrics.map(([name,k])=>`<div><span>${name}</span><b>${delta(d[k])}</b><small>${t('Toplam','Total')} ${format(c[k])}</small></div>`).join('')}</div>
    <p>${t('Alınan paket','Received packets')} Δ ${format(h.received)} · FCS ${format(h.fcs_ppm)} ppm</p>
    ${history.length?timeline(history,p):''}
    <p class="net-hint">${t('Δ önceki ölçüme göre farktır. Çizgi, veri olmadığını gösterir. Paket atımı tek başına kablo arızası sayılmaz.',
    'Δ is the change since the previous reading. A dash means unavailable. Discards alone do not indicate a cable fault.')}</p>`;
}

export async function renderNetwork(key,params) {
  const map=key==='topology', switches=await api('/network');
  const id=Number(params.get('switch')), number=Number(params.get('port'));
  const ports=total(switches);
  const actions=`<div class="heading-actions"><a class="button" href="#${map?'health':'topology'}${id?'?switch='+id:''}">${map?healthTitle:mapTitle} ↗</a>
    <button class="button" data-action="retry">${t('Yenile','Refresh')}</button></div>`;
  const head=heading(map?mapTitle:healthTitle,map?
    t('Düz çizgi kayıtlı kabloyu, kesikli çizgi son gözlemi gösterir. Ayrıntılar için portu seçin.','Solid lines show registered cables. Dashed lines show observations. Select a port for details.'):
    t('Son taramadaki hata artışlarını inceleyin ve fiziksel bağlantı şüphesini kaydedin.','Review error increases from the last scan and log suspected physical faults.'),actions);
  if(!switches.length) return {html:head+empty(t('Etkin switch kaydı yok.','No active switches.')),after:()=>{}};
  const summary=`<div class="net-summary"><b>${switches.length}</b> switch <b>${distinct(ports)}</b> ${t('bağlı makine','linked machines')}
    <b>${ports.filter(recorded).length}</b> ${t('kayıtlı kablo','registered cables')} <b>${ports.filter(p=>alarm(p.health)).length}</b> ${t('fiziksel bağlantı uyarısı','physical link alerts')}</div>`;
  const html=head+`<section class="panel net-panel">${summary}${toolbar(switches,id,map)}
    ${map?`<div class="net-area" tabindex="0" aria-label="${mapTitle}"><div class="net-canvas"></div></div>`:
      '<div class="net-split"><div id="net-list"></div><div id="net-detail"></div></div>'}</section>`;
  function after() {
    const picker=document.querySelector('#net-switch'), search=document.querySelector('#net-search'), filter=document.querySelector('#net-filter');
    let selected=switches.find(s=>s.id===id)?.ports.find(p=>p.number===number)?.id, seq=0;
    if(map) bindMap(document.querySelector('.net-area'));
    async function draw(){
      const version=++seq;
      const scope=switches.filter(s=>!picker.value||s.id===Number(picker.value));
      const q=search.value.trim().toLowerCase(), type=filter.value;
      if(map){
        document.querySelector('.net-canvas').innerHTML=diagram(scope,q,type);
        document.querySelector('.net-area').scrollTo(0,0);
        return;
      }
      const list=scope.flatMap(s=>s.ports.filter(p=>matches(s,p,q,type,false)).map(p=>({s,p})));
      const score=({p})=>p.health.state==='critical'?4:alarm(p.health)?3:attention(p)?2:p.connection_id?1:0;
      list.sort((a,b)=>score(b)-score(a));
      const entry=list.find(x=>x.p.id===selected)||list[0];
      selected=entry?.p.id;
      const nav=document.querySelector('#net-list'), panel=document.querySelector('#net-detail');
      nav.innerHTML=portRows(list,selected);
      panel.innerHTML='';
      if(!entry)return;
      const {s,p}=entry;
      const display=history=>{
        panel.innerHTML=portView(s,p,history);
        const open=panel.querySelector('#net-incident');
        if(open)open.onclick=async()=>{
          open.disabled=true;
          try {
            const result=await api(`/port-health/${p.health.observation_id}/incident`,{method:'POST'});
            if(open.isConnected) location.hash='incident/'+result.id;
          }catch(err){toast(err.message);open.disabled=false;}
        };
      };
      display([]);
      try {
        const history=await api(`/ports/${p.id}/health`);
        if(seq===version && panel.isConnected && history.length){
          // Yeni tarama gelirse eski özet ile yeni grafiği karıştırma.
          if(p.health.observation_id && history[0].observation_id!==p.health.observation_id){
            panel.insertAdjacentHTML('beforeend',`<p>${t('Yeni tarama var. Ekranı yenileyin.','A new scan is available. Refresh to view it.')}</p>`);
          } else {
            panel.querySelector('.net-hint').insertAdjacentHTML('beforebegin',timeline(history,p));
          }
        }
      }catch(err){toast(err.message);}
    }
    if(!map)document.querySelector('#net-list').onclick=ev=>{
      const row=ev.target.closest('[data-pick]');
      if(row){selected=Number(row.dataset.pick);draw();document.querySelector('[aria-pressed=true].net-port')?.focus({preventScroll:true});}
    };
    picker.onchange=()=>{
      selected=null;
      window.history.replaceState(null,'','#'+key+(picker.value?'?switch='+picker.value:''));
      document.querySelector('.heading-actions a').href='#'+(map?'health':'topology')+(picker.value?'?switch='+picker.value:'');
      draw();
    };
    filter.onchange=search.oninput=draw;
    draw();
  }
  return {html,after};
}
