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

// Aynı VLAN numarası farklı switch'lerde farklı adlarla tanımlanabilir.
function vlanList(ports) {
  const names = new Map();
  for(const p of ports) for(const v of p.vlan?.members || []) {
    if(!names.has(v.id)) names.set(v.id, new Set());
    if(v.name) names.get(v.id).add(v.name);
  }
  return [...names].sort(([a],[b])=>a-b).map(([id,set])=>({id,name:set.size===1?[...set][0]:''}));
}

const vlanColor = id => ['teal','blue','brown','purple','rose','slate'][(id%10+Math.floor(id/10)+5)%6];
const vlanLabel = v => 'VLAN '+v.id+(v.name?' · '+v.name:'');
const mapUrl = (id, vlan, vid=0) => {
  const query=new URLSearchParams();
  if(vlan)query.set('view','vlan');
  if(id)query.set('switch',id);
  if(vlan && vid)query.set('vlan',vid);
  return '#topology'+(query.size?'?'+query:'');
};

function mapModes(id,vlan) {
  return `<nav class="net-modes" aria-label="${t('Topoloji görünümü','Topology view')}">
    <a href="${mapUrl(id,false)}" ${!vlan?'aria-current="page"':''}>${t('Fiziksel','Physical')}</a>
    <a href="${mapUrl(id,true)}" ${vlan?'aria-current="page"':''}>VLAN</a></nav>`;
}

function vlanFilters(groups, selected) {
  return [ {id:0}, ...groups ].map(v=>`<button type="button" data-vid="${v.id}"
    class="vlan-filter ${v.id?'vc-'+vlanColor(v.id):''}" aria-pressed="${v.id===selected}">
    ${v.id?e(vlanLabel(v)):t('Tümü','All')}</button>`).join('');
}

function vlanTag(v, selected) {
  return `<span class="vlan-tag vc-${vlanColor(v.id)} ${selected && selected!==v.id?'vlan-other':''}"
    title="${e(vlanLabel(v))} · ${v.tagged?t('Etiketli','Tagged'):t('Etiketsiz','Untagged')}">VLAN ${v.id}</span>`;
}

// Hatlar aynı fiziksel porta bağlanır. Kalabalık trunk'larda seçili VLAN her zaman çizilir.
const laneLimit=4;
function trunkLanes(members, selected) {
  const sorted=[...members].sort((a,b)=>a.id-b.id);
  const lanes=sorted.slice(0,laneLimit);
  if(selected && !lanes.some(v=>v.id===selected))lanes[lanes.length-1]=sorted.find(v=>v.id===selected);
  const height=lanes.length*36;
  const center=height/2;
  return `<span class="trunk-lanes" style="height:${height}px">${lanes.map((v,i)=>{
    const y=i*36+18;
    const start=center+(y-center)*16/Math.max(36,height-36);
    return `<span class="trunk-lane vc-${vlanColor(v.id)} ${selected && selected!==v.id?'is-muted':''}">
      <svg aria-hidden="true" viewBox="0 0 100 ${height}" preserveAspectRatio="none">
        <path d="M0 ${start} C12 ${start} 10 ${y} 28 ${y} H72 C90 ${y} 88 ${center} 100 ${center}" vector-effect="non-scaling-stroke"/>
      </svg>${vlanTag(v,selected)}</span>`;
  }).join('')}</span>`;
}

function toolbar(switches, id, map, vlan) {
  return `<div class="net-tools">
    ${map?mapModes(id,vlan):''}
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

function matches(s,p,query,filter,map,vid=null) {
  // Sessiz cihazın MAC kaydı switch'te zaman aşımına uğrar; bağlantısı olan port yine de gösterilir.
  const observed = p.endpoints.length || p.neighbor || p.uplink || p.oper_status==='up';
  if (vid!==null) {
    if(!p.vlan || (vid && !p.vlan.members.some(v=>v.id===vid)))return false;
  } else if (map && !(recorded(p) || observed || attention(p))) return false;
  if (filter==='alerts' && !attention(p) || filter==='registered' && !recorded(p)
      || filter==='observed' && !observed || filter==='active' && p.oper_status!=='up') return false;
  if(vid!==null && (p.vlan.mode.includes(query) || p.vlan.members.some(v=>vlanLabel(v).toLowerCase().includes(query))))return true;
  return !query || [s.asset_code,s.location,p.zone,p.cable_label,p.asset_code,p.device_name,p.mac,p.ip,
    p.neighbor,'port '+title(p.number), ...p.endpoints.flatMap(d=>[d.mac,d.ip,d.lldp_name,d.asset_code])]
    .some(v=>v && v.toLowerCase().includes(query));
}

function branch(s,p,observedOnly,vid) {
  const vlan=vid!==null;
  const trunk=vlan && p.vlan.mode==='trunk';
  const color=vlan?'vc-'+vlanColor(p.vlan.members[0].id):'';
  const h = p.health;
  const macs = p.endpoints.map(d=>d.mac);
  const mismatch = !p.uplink && macs.length && p.mac && !macs.includes(p.mac.toUpperCase());
  const single = !p.uplink && p.endpoints.length===1 ? p.endpoints[0] : null;
  const seenElsewhere = single?.registered_port && single.registered_port!==p.id;
  const unknown = !p.uplink && macs.length<=4 && p.endpoints.some(d=>d.match==='unknown');
  const showRecord = recorded(p) && !observedOnly;
  const node = showRecord ? p.asset_code : single?.asset_code || p.neighbor || single?.lldp_name || (p.uplink?'Uplink':macs[0]) || (p.oper_status==='up'?t('Bağlı cihaz','Connected device'):t('Kayıtsız port','Unregistered port'));
  const trunkInfo = trunk && p.vlan.members.every(v=>v.tagged) ? t('Etiketli trafik','Tagged traffic') :
    t('Etiketsiz VLAN mevcut','Untagged VLAN present');
  const info = trunk ? (showRecord?p.interface_name:trunkInfo) :
    showRecord ? [p.interface_name,p.zone,p.criticality==='high'?t('Yüksek kritiklik','High criticality'):null].filter(Boolean).join(' · ')
    : p.uplink ? t('Uplink gözlemi','Observed uplink') : t('Gözlem','Observation');
  const wireText = showRecord ? p.cable_label : trunk ? p.vlan.members.length+' VLAN' : p.uplink ? 'Uplink' : t('Gözlem','Observation');
  const warning = alarm(h) ? states[h.state] :
    seenElsewhere ? t('Farklı port','Different port') : unknown ? t('Tanımsız cihaz','Unknown device') :
    mismatch ? t('Farklı MAC','Different MAC') :
    p.oper_status==='down'?t('Bağlantı yok','Down'):attention(p)?states[h.state]:'';
  const observed = trunk ? '' : p.uplink ? [p.neighbor,macs.length+' MAC'].filter(Boolean).join(' · ') :
    p.endpoints.map(d=>[d.mac,d.ip].filter(Boolean).join(' · ')).join(', ') || p.neighbor ||
    (!showRecord && p.oper_status==='up' ? t('Son taramada MAC görülmedi','No MAC seen in last scan') : '');
  return `<div class="net-branch ${vlan?'vlan-branch '+(trunk?'vlan-trunk':color):''} ${showRecord?'':'net-dashed'} ${warning?'net-caution':''}">
    <a class="net-wire" href="${route(s,p)}" title="${e(wireText)} · ${link(p)} · ${states[h.state]}">
      <b>Port ${title(p.number)}${vlan?' · '+(trunk?'Trunk':'Access'):''}</b><span>${e(wireText)}</span>
      ${trunk?trunkLanes(p.vlan.members,vid):''}</a>
    <div class="net-node" data-zone="${(p.zone_id || 0)%4}">
      <div><a class="mono" href="${showRecord?(p.device_type==='switch'?'#switch/':'#device/')+p.device_id:single?.device_id?'#device/'+single.device_id:route(s,p)}">${e(node)}</a>
      ${warning?`<a href="${route(s,p)}" class="net-warn">${e(warning)}</a>`:''}</div>
      ${vlan && (!trunk || p.vlan.members.length>laneLimit)?'<div class="vlan-tags">'+p.vlan.members.map(v=>vlanTag(v,vid)).join('')+'</div>':''}
      <small>${e(info)} ${p.incidents && showRecord?' · '+p.incidents+' '+t('açık arıza','open incidents'):''}</small>
      ${observed?`<small class="mono" title="${e(observed)}">${e(observed)}</small>`:''}
    </div></div>`;
}

function vlanBranches(s, shown, observedOnly, vid) {
  const access=new Map(), trunks=[];
  for(const p of shown) {
    if(p.vlan.mode==='trunk'){trunks.push(p); continue;}
    const id=p.vlan.members[0].id;
    if(!access.has(id))access.set(id,[]);
    access.get(id).push(p);
  }
  const groups=[...access].map(([id,ports])=>({color:'vc-'+vlanColor(id),ports}));
  if(trunks.length)groups.splice(Math.ceil(groups.length/2),0,{color:'trunk-group',ports:trunks});
  const paths=groups.map(g=>`<g class="${g.color}"><path/><circle r="4"/></g>`).join('');
  return `<svg class="vlan-routes" aria-hidden="true">${paths}</svg>`+groups.map(g=>
    `<div class="vlan-group ${g.color}">${g.ports.map(p=>branch(s,p,observedOnly,vid)).join('')}</div>`
  ).join('');
}

// Ölçüleri çizim alanına göre hesapla. Yakınlaştırma ve satır kaymaları bağlantıları koparmasın.
function trackVlanRoutes(tree) {
  const hub=tree.querySelector('.net-hub'), svg=tree.querySelector('.vlan-routes');
  const groups=[...tree.querySelectorAll('.vlan-group')];
  function trace(){
    const box=svg.getBoundingClientRect(), source=hub.getBoundingClientRect();
    if(!box.width || !box.height)return;
    const stacked=source.bottom<=box.top+1;
    svg.setAttribute('viewBox',`0 0 ${box.width} ${box.height}`);
    groups.forEach((group,i)=>{
      const first=group.firstElementChild.getBoundingClientRect();
      const last=group.lastElementChild.getBoundingClientRect();
      const x=first.left-box.left+1, y=(first.top+first.bottom+last.top+last.bottom)/4-box.top;
      const fraction=(i+1)/(groups.length+1);
      const startY=stacked?0:source.top-box.top+source.height*fraction;
      const startX=stacked?x*(1-(i+.5)/groups.length):0;
      const radius=Math.min(6,x-startX);
      const path=stacked?`M${startX} 0 V${y-radius} Q${startX} ${y} ${startX+radius} ${y} H${x}`:
        `M0 ${startY} C${x*.6} ${startY} ${x*.4} ${y} ${x} ${y}`;
      const line=svg.children[i];
      line.firstElementChild.setAttribute('d',path);
      line.lastElementChild.setAttribute('cx',startX);
      line.lastElementChild.setAttribute('cy',startY);
    });
  }
  const observer=new ResizeObserver(trace);
  for(const el of [hub,svg,...groups])observer.observe(el);
  return observer;
}

export function diagram(switches, query='', filter='all', vid=null) {
  const vlan=vid!==null;
  if(vlan && !switches.some(s=>s.ports.some(p=>p.vlan)))return empty(t(
    'Bu seçimde VLAN üyeliği bulunamadı. Diğer switch’leri görmek için “Tüm switch’ler” seçeneğini kullanın.',
    'No VLAN membership data for this selection. Select All switches to see other switches.'));
  return switches.map(s=>{
    const shown = s.ports.filter(p=>matches(s,p,query,filter,true,vid));
    if(vlan){
      if(!shown.length)return '';
      const order=p=>p.vlan.mode==='trunk'?4095:p.vlan.members[0].id;
      shown.sort((a,b)=>order(a)-order(b)||a.number-b.number);
    }
    const switchMatch = [s.asset_code,s.name,s.location].some(v=>v?.toLowerCase().includes(query));
    if (!shown.length && (!switchMatch || filter!=='all')) return '';
    const connected = s.ports.filter(recorded);
    const switchesBelow = connected.filter(p=>p.device_type==='switch').length;
    const groups=vlan?vlanList(s.ports):[];
    return `<section class="net-tree ${vlan?'vlan-tree':''}">
      <div class="net-hub">
        <small>${e(s.location)} · ${s.ports.length} port</small>
        <a href="${switchLink(s)}" class="mono">${e(s.asset_code)}</a>
        ${vlan?`<div class="vlan-key">${groups.map(v=>`<span class="vc-${vlanColor(v.id)}">${e(vlanLabel(v))}</span>`).join('')}</div>
        <p>${shown.filter(p=>p.vlan.mode==='access').length} access · ${shown.filter(p=>p.vlan.mode==='trunk').length} trunk</p>`:
        `<p>${switchesBelow?switchesBelow+' switch · ':''}${distinct(connected)} ${t('makine','machines')} · ${distinct(connected.filter(p=>p.criticality==='high'))} ${t('kritik','critical')}</p>`}
        <small>${source(s)}</small>
        ${s.last_status==='error'?`<strong>${t('Son tarama başarısız','Last scan failed')}</strong>`:''}
        <a class="net-hub-link" href="#health?switch=${s.id}">${healthTitle} ↗</a>
      </div>
      <div class="net-branches">${vlan?vlanBranches(s,shown,filter==='observed',vid):shown.map(p=>branch(s,p,filter==='observed',vid)).join('') ||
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
  const vlan=map && params.get('view')==='vlan';
  const ports=total(switches);
  const vlanSwitches=switches.filter(s=>s.ports.some(p=>p.vlan));
  const actions=`<div class="heading-actions"><a class="button" href="#${map?'health':'topology'}${id?'?switch='+id:''}">${map?healthTitle:mapTitle} ↗</a>
    <button class="button" data-action="retry">${t('Yenile','Refresh')}</button></div>`;
  const head=heading(map?mapTitle:healthTitle,vlan?
    t('Her renk bir VLAN’ı gösterir. Trunk portunda ayrılan hatlar aynı fiziksel bağlantıyı paylaşır.',
      'Each color represents a VLAN. Lines branching from a trunk share one physical link.'):map?
    t('Düz çizgi kayıtlı kabloyu, kesikli çizgi son gözlemi gösterir. Ayrıntılar için portu seçin.','Solid lines show registered cables. Dashed lines show observations. Select a port for details.'):
    t('Son taramadaki hata artışlarını inceleyin ve fiziksel bağlantı şüphesini kaydedin.','Review error increases from the last scan and log suspected physical faults.'),actions);
  if(!switches.length) return {html:head+empty(t('Etkin switch kaydı yok.','No active switches.')),after:()=>{}};
  const summary=`<div class="net-summary"><b>${switches.length}</b> switch <b>${distinct(ports)}</b> ${t('bağlı makine','linked machines')}
    <b>${ports.filter(recorded).length}</b> ${t('kayıtlı kablo','registered cables')} <b>${ports.filter(p=>alarm(p.health)).length}</b> ${t('fiziksel bağlantı uyarısı','physical link alerts')}</div>`;
  const overview=vlan?`<div class="net-summary vlan-summary"><span><b>${vlanSwitches.length} / ${switches.length}</b> ${t('switch’te VLAN verisi','switches with VLAN data')}</span>
    <span><b>${vlanList(ports).length}</b> VLAN</span>
    <span><b>${ports.filter(p=>p.vlan?.mode==='access').length}</b> access</span>
    <span><b>${ports.filter(p=>p.vlan?.mode==='trunk').length}</b> trunk</span></div>`:summary;
  const html=head+`<section class="panel net-panel">${overview}${toolbar(switches,id,map,vlan)}
    ${vlan?`<div class="vlan-filters" role="group" aria-label="${t('VLAN filtresi','VLAN filter')}"></div>`:''}
    ${map?`<div class="net-area" tabindex="0" aria-label="${mapTitle}"><div class="net-canvas"></div></div>`:
      '<div class="net-split"><div id="net-list"></div><div id="net-detail"></div></div>'}</section>`;
  function after() {
    const picker=document.querySelector('#net-switch'), search=document.querySelector('#net-search'), filter=document.querySelector('#net-filter');
    let selected=switches.find(s=>s.id===id)?.ports.find(p=>p.number===number)?.id, seq=0;
    const groupPicker=document.querySelector('.vlan-filters');
    const groups=()=>vlanList(total(switches.filter(s=>!picker.value || s.id===Number(picker.value))));
    let vid=null;
    if(vlan){
      const requested=Number(params.get('vlan'));
      vid=groups().some(v=>v.id===requested)?requested:0;
      groupPicker.innerHTML=vlanFilters(groups(),vid);
      groupPicker.onclick=event=>{
        const button=event.target.closest('[data-vid]');
        if(!button)return;
        vid=Number(button.dataset.vid);
        groupPicker.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',b===button));
        window.history.replaceState(null,'',mapUrl(picker.value,true,vid));
        draw();
      };
    }
    let routes=[];
    if(map) bindMap(document.querySelector('.net-area'));
    async function draw(){
      const version=++seq;
      const scope=switches.filter(s=>!picker.value||s.id===Number(picker.value));
      const q=search.value.trim().toLowerCase(), type=filter.value;
      if(map){
        routes.forEach(observer=>observer.disconnect());
        document.querySelector('.net-canvas').innerHTML=diagram(scope,q,type,vid);
        routes=[...document.querySelectorAll('.vlan-tree')].map(trackVlanRoutes);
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
      if(vlan){
        vid=0;
        groupPicker.innerHTML=vlanFilters(groups(),vid);
      }
      if(map){
        const modes=document.querySelector('.net-modes').children;
        modes[0].href=mapUrl(picker.value,false);
        modes[1].href=mapUrl(picker.value,true);
      }
      window.history.replaceState(null,'',map?mapUrl(picker.value,vlan):'#health'+(picker.value?'?switch='+picker.value:''));
      document.querySelector('.heading-actions a').href='#'+(map?'health':'topology')+(picker.value?'?switch='+picker.value:'');
      draw();
    };
    filter.onchange=search.oninput=draw;
    draw();
  }
  return {html,after};
}
