/* One offline interaction layer, shared by Streamlit v2 and the file viewer. */
const r4esc = v => String(v ?? '—').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const r4colors = {'重点预警':'#e53935','关注':'#f59e0b','苗头':'#0071e3','常规':'#879db7'};
const r4lines = ['#e53935','#f59e0b','#2563eb','#7346cb','#137ea0'];
const r4icons = {
 map:'M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3z M9 3v15 M15 6v15',
 chart:'M3 4v16h18 M6 15l5-6 4 3 6-8 M16 4h5v5',
 pin:'M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0 M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
 file:'M6 3h9l4 4v14H5V3h1 M14 3v5h5 M9 12h6 M9 16h5',
 save:'M12 3v12m-5-5 5 5 5-5 M4 15v5h16v-5',
 close:'M6 6l12 12 M18 6L6 18',
 arrow:'M5 12h14m-6-6 6 6-6 6',
 reset:'M4 11a8 8 0 1 1 2 7 M4 5v6h6',
 zoom:'M10 4a6 6 0 1 0 0 12 6 6 0 1 0 0-12 M15 15l5 5 M7 10h6 M10 7v6'
};
function r4icon(id){return `<svg class="ricon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.9" aria-hidden="true"><path d="${r4icons[id]}"/></svg>`}
function r4pair(g){return [g.rid,g.fault]}
function r4match(g,pair){return pair && g.rid===pair[0] && g.fault===pair[1]}
function r4save(name, body, mime){
 const link=document.createElement('a');
 link.href=URL.createObjectURL(new Blob(['\uFEFF',body],{type:mime+';charset=utf-8'}));
 link.download=name.replace(/[\\/:*?"<>|]/g,'_'); link.click();
 setTimeout(()=>URL.revokeObjectURL(link.href),4000);
}
function r4csv(rows){
 return rows.map(row=>row.map(v=>{
   let t=String(v??'');
   if(/^\s*[=+@-]/.test(t))t="'"+t;
   return '"'+t.replace(/"/g,'""')+'"'
 }).join(',')).join('\r\n')
}
function r4proof(d,g,day=13){
 const [a,b]=g.slices[day];
 return g.ids.slice(a,b).reverse().flatMap(id=>(d.evidence[id]||[]).filter(r=>r[1].slice(0,10)<=d.dates[day]));
}
function r4table(fields,rows){
 const counts=new Map();
 for(const row of rows)counts.set(row[0],(counts.get(row[0])||0)+1);
 function cell(value,i){
   const field=fields[i], text=r4esc(value);
   const content=field==='脱敏地点'?`<span class="raddress" title="${text}">${text}</span>`:text;
   const badge=i===0&&counts.get(value)>1?'<small>已合并</small>':'';
   return `<td data-field="${r4esc(field)}">${content}${badge}</td>`;
 }
 return `<div class="rscroll"><table class="rproof"><thead><tr>${fields.map(k=>`<th scope="col" data-field="${r4esc(k)}">${r4esc(k)}</th>`).join('')}</tr></thead>
 <tbody>${rows.map(row=>`<tr>${row.map(cell).join('')}</tr>`).join('')}</tbody></table></div>`
}
function r4download(d,g,a) {
 const rows=r4proof(d,g), e=r4esc;
 const title=`${e(a.name)} · ${e(g.fault)}研判报告`;
 const report=`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>${title}</title>
 <style>body{font:16px/1.6 "Noto Sans SC","Source Han Sans SC","PingFang SC","Microsoft YaHei UI","Microsoft YaHei",sans-serif;color:#172a45;max-width:1320px;margin:32px auto;padding:0 22px}h1{font-size:32px}h2{font-size:20px;color:#065db4}p{padding:10px 14px;background:#eff6ff}table{border-collapse:collapse;width:100%;font-size:16px;font-variant-numeric:tabular-nums}td,th{text-align:left;padding:8px;border:1px solid #dbe3ed;word-break:break-word}th{background:#edf3fa}small{display:block;color:#0065ca}@page{size:landscape}@media print{td,th{font-size:10px;padding:4px}}</style>
 <h1>${title}</h1>${e(d.source)}　·　${e(a.county)} / ${e(a.town)} / ${e(a.grid)}　·　截至 ${d.dates[13]}
 <h2>${e(g.level)}　近 ${d.days} 天 ${g.n} 起独立事件</h2>
 已识别 ${g.users} 个账号，另有 ${g.missing} 起无账号。原单户标记命中 ${g.repeat??'—'} 起。仅台账报障 ${g.manual} 起。<br>
 分光器线索　${e(g.splitter)}　　疑似原因　${e(g.lead)}（待现场核实）
 <p>建议　${e(g.action)}</p><h2>近 14 天走势　关注 ≥ ${d.watch} 起 · 重点 ≥ ${d.focus} 起</h2>
 <table><tr>${d.dates.map(x=>`<th>${x.slice(5)}</th>`).join('')}</tr><tr>${g.curve.map((x,i)=>`<td>${d.dates[i]<d.first?'—':x}</td>`).join('')}</tr></table>
 <h2>脱敏工单证据 · ${rows.length} 条</h2>${r4table(d.fields,rows)}
 <p>同一聚合事件号只计一次。按首次发生时间统计，无账号报障不折算为已知户数。历史覆盖以导入记录为限。</p></html>`;
 r4save(a.name+'_'+g.fault+'_'+d.dates[13]+'_研判报告.html',report,'text/html')
}

/* A fixed, illustrative street texture. No geographic coordinates or external tiles. */
function r4base(){
 const river='M-30 290 C110 345 168 169 319 157 S490 260 584 239 S737 75 880 103 S1032 172 1230 37';
 const roads=[
 'M-20 74 L175 90 Q246 91 290 50 L370 -12 M-20 185 L119 203 L253 127 L416 97 L538 108 Q584 117 606 149 L697 286 L833 355',
 'M24 351 L208 266 L307 267 Q372 268 431 210 L508 148 L603 116 L736 116 L859 60 L976 58 L1222 13',
 'M-8 305 L140 326 L304 325 L580 275 L743 233 L967 238 L1210 184',
 'M69 -8 L66 115 Q62 152 98 177 L165 237 L217 355 M190 -12 L225 150 L319 358 M332 -14 L353 166 L345 345',
 'M447 -20 L410 101 L395 284 L419 360 M544 -24 L561 123 L572 168 L645 346 M743 -14 L708 102 Q691 187 755 228 L820 351',
 'M817 -12 L839 78 L913 171 L997 364 M968 -20 L975 59 L1063 217 L1173 357 M1100 -22 L1075 98 L1088 177 L1130 337',
 'M652 355 Q684 298 766 291 L952 269 L1188 270 L1210 260 M-20 122 L132 141 L220 127 L382 104',
 'M-20 237 Q28 215 79 222 L134 228 L269 184 L450 158 L633 155 L767 144 L920 172 L1112 150 L1230 148'
 ].join(' ');
 const park='M23 6l91 8-5 45-91-7Z M342 219l45-11-3 43-38 10Z M208 290l71-8 14 32-65 6Z M531 16l67 4-13 63-43-4Z M703 21l49 7-15 59-49-5Z M788 165l54-5 14 54-43 12Z M918 279l42-5 18 45-64 6Z M1148 88l57-27 10 64-58 13Z M1064 280l33-3 12 60-55-2Z M72 162l47 6-10 28-26-9Z M460 298l63-8 15 40-71 9Z';
 const border='M620 -5L610 47 633 57 621 103 642 133 639 192 618 215 627 255 609 280 601 353 M897 -5 L890 57 851 70 863 105 903 136 899 167 916 192 900 246 871 266 883 352';
 return `<svg class="rbase" aria-hidden="true" viewBox="0 0 1200 342" preserveAspectRatio="none">
 <defs>${[[-8,0],[15,1],[4,2]].map(([angle,i])=>`<pattern id="parcel${i}" x="0" width="113" height="76" patternUnits="userSpaceOnUse" patternTransform="rotate(${angle})">
 <path d="M0 0H113V76H0Z M31 0V76 M79 36V76 M57 0V36 M0 36H113 M0 55H31 M57 18H113" fill="none" stroke="#fff" stroke-width="2.2" opacity=".88"/>
 <path d="M7 6h13v6H7z M7 16h13v12H7z M37 8h14v21H37z M38 41h30v6H38z M39 52h15v17H39z M86 42h20v26H86z M68 23h17v8H68z M95 24h11v6H95z" fill="#c8d6e2" opacity=".40"/></pattern>`).join('')}
 </defs>
 <path fill="#e9f0f6" d="M0 0H1200V342H0Z"/>
 <path fill="#e2edf9" d="M0 0H620L610 47 633 57 621 103 642 133 639 192 618 215 627 255 609 280 601 342H0Z"/>
 <path fill="url(#parcel0)" d="M0 0H642L622 342H0Z"/><path fill="url(#parcel1)" d="M618 0H930L887 342H618Z"/><path fill="url(#parcel2)" d="M886 0H1200V342H880Z"/>
 <path d="${park}" fill="#cce3d8" opacity=".92"/>
 <path d="${river}" fill="none" stroke="#cce4df" stroke-width="26"/><path d="${river}" fill="none" stroke="#a4d5f9" stroke-width="16"/>
 <path d="M885 113Q890 211 824 242T727 351" fill="none" stroke="#a4d5f9" stroke-width="8"/>
 <path d="${roads}" stroke="#ccdae7" stroke-width="7" fill="none"/><path d="${roads}" stroke="#fff" stroke-width="4.5" fill="none"/>
 <path d="${border}" stroke="#88a4c2" stroke-width="1.8" stroke-dasharray="7 5" fill="none"/>
 </svg>`
}
const r4slots=[
 [156,127],[54,92],[244,84],[63,191],[212,192],[304,134],
 [369,231],[300,194],[478,213],[313,296],[425,290],[537,269],
 [502,110],[388,66],[564,50],[383,152],[454,146],[578,175],
 [142,268],[52,251],[224,247],[75,313],[253,316],[551,315],
 [677,82],[761,95],[841,73],[707,151],[808,146],
 [704,217],[837,200],[660,291],[768,281],[852,295],
 [949,78],[1046,87],[1150,63],[974,151],
 [1033,241],[1156,163],[939,285],[1130,295]
];

function mountRadar(root,d,state,emit){
 const e=r4esc, q=s=>root.querySelector(s), all=s=>Array.from(root.querySelectorAll(s));
 const areas=new Map(d.areas.map(a=>[a.rid,a]));
 const groups=d.groups.map((g,i)=>({...g,i,a:areas.get(g.rid)})).filter(g=>g.a);
 const totals=new Map();
 for(const g of groups)totals.set(g.rid,(totals.get(g.rid)||0)+g.n);
 const frequency=()=>state.frequency&&!state.fault;
 const value=g=>frequency()?totals.get(g.rid):g.n;
 const counties=[...new Set(d.areas.map(a=>a.county))];
 const faults=[...new Set(groups.map(g=>g.fault))].sort();
 const sample=d.areas.length===42 && d.areas.every((a,i)=>a.rid==='R'+String(i+1).padStart(3,'0'));
 const date=i=>d.dates[i].slice(5).replace('-','/');
 const choices=(items,key,label)=>`<select class="rfilter" data-filter="${key}" aria-label="${label}"><option value="">${label}</option>${items.map(x=>`<option ${state[key]===x?'selected':''}>${e(x)}</option>`).join('')}</select>`;
 const tag=(g)=>`<span class="rlevel" style="--ink:${r4colors[g.level]}">${g.level}</span>`;
 const marker=(g)=>`<i class="rdot" style="background:${r4colors[g.level]}"></i>`;
 const button=(id,name,icon,primary=false)=>`<button type="button" class="rbtn ${primary?'rprimary':''}" data-action="${id}">${r4icon(icon)}${name}</button>`;
 if(!counties.includes(state.county))state.county='';
 if(!faults.includes(state.fault))state.fault='';
 let chosen, filtered, chartSet, lastSize='';
 let disposed=false;
 function pick(i,focus=false){
   const g=groups.find(g=>g.i===i);
   if(!g)return;
   state.pair=r4pair(g);render();
   if(focus)q('.rnode.is-picked')?.focus({preventScroll:true})
 }
 function pins(){
   const best=new Map();
   for(const g of filtered)if(!best.has(g.rid))best.set(g.rid,g);
   if(chosen&&!frequency())best.set(chosen.rid,chosen);
   let places=d.areas.filter(a=>!state.county||state.county===a.county);
   const zones=sample&&!state.county;
   const projected=zones?places:places.slice().sort((a,b)=>a.county.localeCompare(b.county)||a.town.localeCompare(b.town));
   const ncol=Math.ceil(Math.sqrt(projected.length*2.6)),nrow=Math.ceil(projected.length/ncol);
   const canvas=q('.rcanvas'),w=canvas.clientWidth||1100,h=canvas.clientHeight||330;
   const slots=projected.map((a,i)=>{
     let [x,y]=zones?r4slots[i]:[1200*((i%ncol)+.5+(ncol-Math.min(ncol,projected.length-Math.floor(i/ncol)*ncol))/2)/ncol,
                     39+(Math.floor(i/ncol)+.5)*287/nrow];
     const g=best.get(a.rid), hot=g && g.level!=='常规';
     const sel=g && g.rid===chosen?.rid;
     const r=sel?24:g&&frequency()?Math.min(21,13+value(g)):g?.level==='苗头'?10:hot?Math.min(21,13+g.n):g?7:5;
     return {a,g,hot,sel,x:x*w/1200,y:y*h/342,r};
   }).sort((a,b)=>(!!b.sel-!!a.sel)||(!!b.hot-!!a.hot)||((b.g?.n||0)-(a.g?.n||0)));
   const labels=[], captions=[];
   const dense=slots.filter(p=>p.hot).length>14;
   const zoneNames=zones?[[288,24],[747,24],[1054,24]]:[[600,24]];
   zoneNames.forEach(([x,y],i)=>{
     const name=zones?counties[i]:state.county||(counties.length===1?counties[0]:'服务网格');
     const matches=new Set(filtered.filter(g=>g.a.county===name&&g.level!=='常规').map(g=>g.rid));
     const suffix=(zones||counties.length===1||state.county)?(matches.size?matches.size+' 处异常':'暂无异常'):'分区示意';
     captions.push(`<span class="rzonename" style="left:${x/12}%">${e(name)}<small>${suffix}</small></span>`);
     labels.push([x*w/1200-89,0,178,40]);
   });
   const intersects=([x,y,b,h],[u,v,c,d])=>x<u+c+3&&x+b+3>u&&y<v+d+2&&y+h+2>v;
   const obstacles=slots.filter(p=>p.hot||p.sel).map(({x,y,r})=>[x-r-3,y-r-3,r*2+6,r*2+6]);
   let nodes=[];
   for(const p of slots){
     const {a,g,hot,sel,x,y,r}=p;
     const position=`left:${100*x/w}%;top:${100*y/h}%;`;
     if(!g){
       nodes.push(`<span class="rnone" title="${e(a.name)} · 窗口内无匹配事件" style="${position}"></span>`);continue
     }
     const title=`${e(a.county)} · ${e(a.town)} · ${e(a.name)}　全片区 ${totals.get(g.rid)} 起　${e(g.fault)} ${g.n} 起　${g.level}`;
     const ink=r4colors[g.level], style=`${position}--ink:${ink};--dim:${2*r}px`;
     const num=sel||frequency()||(hot&&g.level!=='苗头')?value(g):'';
     nodes.push(`<button type="button" class="rnode ${sel?'is-picked':''} ${hot?'hot':''} ${g.level==='重点预警'?'priority':''}" data-pick="${g.i}" title="${title}" aria-label="${title}" aria-pressed="${!!sel}" style="${style}">${num}</button>`);
     if(!sel&&(!hot||g.level==='苗头'||(dense&&(!['重点预警'].includes(g.level)||labels.length>zoneNames.length+6))))continue;
     const len=Math.min(a.name.length,7)*16+24, bh=30;
     const locations=[[x-len/2,y-r-42],[x+r+11,y-15],[x-r-len-11,y-15],[x-len/2,y+r+11]];
     const positions=locations.map(([u,v])=>[Math.min(w-len-3,Math.max(3,u)),v,len,bh]);
     const box=positions.find(b=>b[1]>=3 && b[1]+bh<h-3 && ![...labels,...obstacles].some(o=>intersects(o,b)));
     if(!box)continue;
     labels.push(box);
     nodes.push(`<button class="rname ${sel?'is-picked':''}" title="${title}" style="left:${box[0]}px;top:${box[1]}px;width:${len}px;--ink:${ink}" data-pick="${g.i}">${e(a.name)}</button>`)
   }
   canvas.innerHTML=(zones?r4base():r4base().replace('stroke="#88a4c2"','stroke="none"'))+captions.join('')+nodes.join('');
 }
 function detail(){
   if(!chosen)return '<div class="rempty">未找到匹配的独立事件<br>请更换统计窗口或清除筛选</div>';
   const g=chosen, a=g.a;
   const leaders=filtered.slice(0,3);
   const top=leaders.includes(g)?leaders:[...leaders.slice(0,2),g];
   const tabs=top.map(x=>`<button class="rpill" title="${e(x.a.name)} · ${e(x.fault)}" data-pick="${x.i}" aria-pressed="${g===x}">${marker(x)}<span>${e(x.a.name)}</span><b>${x.n}</b></button>`).join('');
   return `<div class="rflex rheadright"><h3>${r4icon('pin')}预警详情</h3><button class="rlink" data-action="list">全部组合 · ${filtered.length} ${r4icon('arrow')}</button></div>
   <div class="rcandidates">${tabs}</div>
   <div class="rlocation"><strong>${e(a.name)}</strong>${tag(g)}<span>${frequency()?'片区合计 '+totals.get(a.rid)+' 起 · 以下为单类':e(a.county)+' · '+e(a.town)}</span></div>
   <div class="rmetrics">
    ${[[g.n,'起','独立事件'],[g.users,'个','已识别账号'],[g.missing,'起','无账号报障']].map(([n,u,k])=>`<div><span>${k}</span><b>${n}<small> ${u}</small></b></div>`).join('')}
   </div>
   <div class="rfacts">
    <div><span>故障类别</span><b>${e(g.fault)}</b></div>
    <div><span>分光器</span><b>${e(g.splitter)}</b></div>
    <div><span>疑似原因</span><b>${e(g.lead)}</b></div>
   </div>
   <div class="rrec"><b>排查建议</b>${e(g.action)}</div>
   <div class="rbuttons">${button("evidence","查看工单证据","file",true)}${button("report","导出片区报告","save")}</div>`
 }
 function chart(){
   if(!chosen)return;
   const stage=q('.rgraph'), w=Math.max(620,stage.clientWidth||1540),h=stage.clientHeight||190;
   const bottom=h-33,top=15, left=51,right=w-121;
   const max=Math.max(d.focus,...chartSet.flatMap(g=>g.curve));
   const x=i=>left+(right-left)*i/13,y=v=>bottom-(bottom-top)*v/(max+.5);
   const labels=[], paths=[], dates=[], hit=[];
   const thresholds=d.focus===d.watch?[[d.focus,'关注 / 重点','#d92d2d']]:[[d.watch,'关注','#b76704'],[d.focus,'重点','#d92d2d']];
   const step=Math.max(1,Math.ceil(max/5));
   for(let i=0;i<=max;i+=step){
    labels.push(`<path d="M${left} ${y(i)}H${right}" stroke="#e0e7f0"/><text x="30" text-anchor="end" y="${y(i)+5}">${i}</text>`)
   }
   for(const [v,t,c] of thresholds){
    labels.push(`<path d="M${left} ${y(v)}H${right}" stroke="${c}" stroke-dasharray="7 6" opacity=".63" stroke-width="1.7"/><text x="${right+13}" y="${y(v)+5}" fill="${c}" font-weight="600">${t} ${v} 起</text>`)
   }
   const lineColor=g=>curveColor(g);
   for(const g of [...chartSet.filter(g=>g!==chosen),chosen]){
     const active=g===chosen,c=lineColor(g);
     const ii=d.dates.flatMap((t,i)=>t>=d.first?[i]:[]);
     if(!ii.length)continue;
     const line=ii.map(i=>x(i)+','+y(g.curve[i])).join(' ');
     if(active)paths.push(`<polygon fill="url(#rvfill)" points="${x(ii[0])},${bottom} ${line} ${right},${bottom}"/>`);
     paths.push(`<g opacity="${active?1:.60}"><polyline points="${line}" stroke="${c}" fill="none" stroke-linejoin="round" stroke-width="${active?4:2.6}"/>`+
       ii.map(i=>`<circle cx="${x(i)}" cy="${y(g.curve[i])}" r="${active?4.7:3.4}" fill="${c}" stroke="white" stroke-width="1.5"/>`).join('')+'</g>');
   }
   const annotations=[];
   for(const [v,t,c] of thresholds){
     const i=chosen.curve.findIndex((n,k)=>n>=v&&d.dates[k]>=d.first);
     if(i<0)continue;
     annotations.push(`<button data-day="${i}" title="查看当日窗口的工单" style="color:${c}">${date(i)} ${i===0?'已达':'达'}${t}线</button>`);
     paths.push(`<circle cx="${x(i)}" cy="${y(chosen.curve[i])}" r="8" fill="white" stroke="${c}" stroke-width="3"/><circle cx="${x(i)}" cy="${y(chosen.curve[i])}" r="3" fill="${c}"/>`);
   }
   q('.rmilestones').innerHTML=annotations.join('') || '近 14 天未触及关注线';
   const n=chosen.n;
   paths.push(`<text fill="${lineColor(chosen)}" text-anchor="end" x="${right-10}" y="${y(n)-10}" stroke="white" stroke-width="5" paint-order="stroke" font-size="17" font-weight="700">${n} 起</text>`);
   d.dates.forEach((t,i)=>{
     if(w>=880||i%2||!i)dates.push(`<text text-anchor="middle" x="${x(i)}" y="${h-8}">${date(i)}</text>`);
     if(t>=d.first)hit.push(`<rect data-day="${i}" x="${x(i)-(right-left)/26}" y="0" width="${(right-left)/13}" height="${h}" fill="transparent"/>`)
   });
   stage.innerHTML=`<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${e(chosen.a.name)}近14天滚动趋势"><defs><linearGradient id="rvfill" x1="0" y1="0" x2="0" y2="1"><stop stop-color="${lineColor(chosen)}" stop-opacity=".1"/><stop offset="1" stop-color="${lineColor(chosen)}" stop-opacity=".008"/></linearGradient></defs>${labels.join('')}${paths.join('')}${dates.join('')}${hit.join('')}</svg><div class="rtip" hidden></div>`;
   const tip=q('.rtip');
   stage.onpointerover=ev=>{
     const idx=ev.target.getAttribute('data-day');
     if(idx===null){tip.hidden=true;return}
     const i=Number(idx);
     tip.innerHTML=`<b>${d.dates[i]}</b>`+chartSet.map(g=>`<div>${e(g.a.name)}　${g.curve[i]} 起</div>`).join('')+'<small>点击查看当日窗口证据</small>';
     tip.style.left=Math.max(0,Math.min(w-222,x(i)+(i>10?-220:14)))+'px';tip.hidden=false;
   };
   stage.onpointerleave=()=>tip.hidden=true
 }

 function dialog(kind,day=13){
   const m=q('dialog'),g=chosen, a=g.a;
   m.classList.toggle('rproof-modal',kind!=='list');
   const close='<button class="rclose" data-action="close" aria-label="关闭">'+r4icon('close')+'</button>';
   if(kind==='list'){
     m.innerHTML=`<div class="rflex"><h3>片区与故障类别 · ${filtered.length} 组</h3>${close}</div>
     <div class="rsub">按风险级别、独立事件数及最近发生时间排序。点选一行查看详情。</div>
     <input type="search" class="rsearch" aria-label="检索片区或故障" placeholder="输入村名、网格、故障或分光器"><div class="rchoices"></div>`;
     const redraw=()=>{
       const word=q('.rsearch').value.trim().toLowerCase();
       q('.rchoices').innerHTML=filtered.filter(v=>[v.a.name,v.a.town,v.a.county,v.fault,v.splitter,v.a.grid].join(' ').toLowerCase().includes(word)).map(v=>
         `<button class="rchoice" data-pick="${v.i}" aria-pressed="${v===g}">${tag(v)}<strong>${e(v.a.name)}</strong><span>${e(v.a.county)} · ${e(v.a.town)}</span><span>${e(v.fault)}</span><b>${v.n} 起</b>${r4icon('arrow')}</button>`).join('')||'<div class="rsub">未找到匹配的组合</div>'
     };
     q('.rsearch').oninput=redraw;redraw()
   }else{
     const rows=r4proof(d,g,day);
     m.innerHTML=`<div class="rflex"><h3>${r4icon('file')}${e(a.name)} · 工单证据</h3>${close}</div>
       <div class="rsub">${e(a.county)} / ${e(a.town)} / ${e(a.grid)}　·　${e(g.fault)}　·　${e(d.source)}</div>
       <div class="rproofline"><select class="rday" aria-label="证据窗口截止日期">${d.dates.map((dt,i)=>`<option value="${i}" ${i===day?'selected':''} ${dt<d.first?'disabled':''}>截至 ${dt} · 近 ${d.days} 天</option>`).join('')}</select>
        <span><b>${rows.length}</b> 条关联记录</span>${r4icon('arrow')}<span><b>${g.curve[day]}</b> 起独立事件</span>
        ${day===13?`<span>已识别 <b>${g.users}</b> 个账号，另有 <b>${g.missing}</b> 起无账号</span>`:''}</div>
       ${rows.length?r4table(d.fields,rows):'<div class="rempty">该统计窗口没有同类事件</div>'}
       <div class="rsub">同一聚合事件号仅计一次，按首次报修日归入窗口。无账号事件不折算为已知户数。疑似原因需现场核实。</div>
       <div class="rbuttons">${rows.length?button('csv','导出脱敏证据 CSV','save'):''}
       ${day===13?button('open','打开区域预警与证据','arrow',true):button('latest','回到最新窗口','arrow',true)}</div>`;
     q('.rday').onchange=ev=>dialog('proof',+ev.target.value);
     const csv=q('[data-action=csv]');
     if(csv)csv.onclick=()=>r4save(a.name+'_'+g.fault+'_'+d.dates[day]+'_证据.csv',r4csv([d.fields,...rows]),'text/csv')
   }
   if(!m.open)m.showModal();
 }
 function curveColor(g){
   return chartSet.length===1&&g.level!=='重点预警'?'#2563eb':r4lines[chartSet.indexOf(g)%r4lines.length]
 }
 function render(){
   filtered=groups.filter(g=>(!state.county||state.county===g.a.county)&&(!state.fault||state.fault===g.fault));
   chosen=filtered.find(g=>r4match(g,state.pair||d.selected))||filtered[0];
   if(chosen)state.pair=r4pair(chosen);
   chartSet=filtered.filter(g=>g.level==='重点预警').slice(0,3);
   if(chosen&&!chartSet.includes(chosen)){
     if(chartSet.length===3)chartSet.pop();
     chartSet.push(chosen)
   }
   const viz=chosen?`<div class="rcard rtrend">
     <div class="rflex rthead"><h3>${r4icon('chart')}近 14 天风险趋势</h3><span class="rmuted">滚动 ${d.days} 天独立事件数</span>
     <div class="rmilestones"></div><span class="rtap">点击日期查看当时的工单</span>
     <div class="rlegend">${chartSet.map(g=>`<button data-pick="${g.i}" aria-pressed="${g===chosen}" title="${e(g.a.town)} · ${e(g.fault)}" style="--ink:${curveColor(g)}"><i></i>${e(g.a.name)}${chartSet.some(o=>o!==g&&o.a.name===g.a.name)?' · '+e(g.fault):''} ${g.n} 起</button>`).join('')}</div></div>
     <div class="rplot"><div class="rgraph"></div></div>
   </div>`:'';
   const legend=Object.keys(r4colors).map(l=>`<span>${marker({level:l})}${l}</span>`).join('');
   root.innerHTML=`<div class="rmain">
     <div class="rcard rleft">
       <div class="rflex rtoolbar"><h3>${r4icon('map')}区域风险态势</h3>
       ${choices(counties,'county','全部区县')}${choices(faults,'fault','全部故障类型')}
       <button class="rreset" aria-label="清除地图筛选" title="清除地图筛选" data-action="reset">${r4icon('reset')}</button>
       <div class="rdays">${[3,7,15,30].map(n=>`<button data-days="${n}" aria-pressed="${d.days===n}">${n} 天</button>`).join('')}</div></div>
       <div class="rcanvas" role="group" aria-label="区域风险点"></div>
       <div class="rflex rfoot">${legend}<span class="rmuted">${state.fault?'已按故障类别筛选':frequency()?'数字为片区合计 · 颜色按单类最高等级':'示意图 · 单类独立事件数'}</span>
       ${state.fault?'':'<button type="button" class="rfreq" data-action="frequency" aria-pressed="'+!!state.frequency+'">'+(frequency()?'查看单类预警':'看片区总频次')+'</button>'}</div>
     </div>
     <div class="rcard rright" aria-live="polite">${detail()}</div></div>${viz}
     <dialog class="rmodal" aria-label="区域预警详情"></dialog>`;
   pins();chart();
   root.onchange=ev=>{const key=ev.target.dataset.filter;if(key){state[key]=ev.target.value;state.pair=null;render()}};
   root.onclick=ev=>{
     const el=ev.target.closest('button,[data-day]');
     if(!el)return;
     const {pick:i,days,action,day}=el.dataset;
     if(i!==undefined){q('dialog')?.close();pick(+i,ev.detail===0);return}
     if(day!==undefined){dialog('proof',+day);return}
     if(days){
       if(+days!==d.days){q('.rdays').classList.add('busy');emit({days:+days,pair:state.pair})}return
     }
     switch(action){
      case 'frequency':state.frequency=!state.frequency;render();break;
      case 'reset': state.fault=state.county='';state.frequency=false;state.pair=null;d.selected=null;render();break;
      case 'evidence':case 'latest':dialog('proof');break;
      case 'list':dialog('list');break;
      case 'close':q('dialog').close();break;
      case 'open':q('dialog').close();emit({open:true,pair:r4pair(chosen)});break;
      case 'report':r4download(d,chosen,chosen.a);break
     }
   };
 }
 render();
 const resize=new ResizeObserver(()=>{
   if(disposed||!q('.rcanvas'))return;
   const size=[root.clientWidth,q('.rcanvas').clientHeight,q('.rgraph')?.clientHeight].join('/');
   if(root.clientWidth && size!==lastSize){lastSize=size;pins();chart()}
 });
 resize.observe(root);
 return ()=>{disposed=true;resize.disconnect();root.onclick=root.onchange=null}
}
