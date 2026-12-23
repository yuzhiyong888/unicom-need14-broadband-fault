const $=s=>document.querySelector(s), tabs=[...document.querySelectorAll('nav button')], pages=[...document.querySelectorAll('section')];
const range=$('#rules input'), panel=$('#rules');
let current=1;
function text(t){let el=document.createElement('span');el.textContent=t;return el.innerHTML}
function plot(i,spec){
 const c=$('#fig'+i);
 if(c.data)Plotly.purge(c);
 c.replaceChildren();
 if(!spec){c.style.height='auto';c.textContent=i===2?'当前阈值下无重点预警片区。':'暂无可比的模拟人工发现日期。';return}
 const f=JSON.parse(JSON.stringify(spec));
 const style=getComputedStyle(c),family=style.getPropertyValue('--rd-face'),size=parseInt(style.getPropertyValue('--rd-body'));
 f.layout.font={family,size,color:'#263e59'};
 for(const [key,axis] of Object.entries(f.layout)){
   if(/^[xy]axis\d*$/.test(key))axis.tickfont={...axis.tickfont,family,size,color:'#4e627a'};
 }
 for(const trace of f.data)if(trace.textfont)Object.assign(trace.textfont,{family,size});
 if(f.layout.legend)f.layout.legend.font={...f.layout.legend.font,family,size};
 // The two analysis plots follow their CSS containers, including after F11 or a projector change.
 if(i===1||i===4)delete f.layout.height;
 if(i===4&&c.clientWidth<700&&f.data[0]?.x){
  const labels=f.data[0].x;
  Object.assign(f.layout.xaxis,{tickmode:'array',tickvals:labels,ticktext:labels.map(label=>label.replace(' · ','<br>')),tickangle:0});
  f.layout.margin.b=44;
 }
 Plotly.newPlot(c,f.data,{...f.layout,autosize:true},{responsive:true,displaylogo:false,displayModeBar:'hover',showLink:false});
}
let mode=1,windowDays=7,viewState={},unmount=null;
function dataNow(){
 const sample=packs[+$('#dataset').value][windowDays];
 const {fixed,variants}=sample,d=variants[range.value];
 const groups=d.order.map(([i,level])=>({...fixed.map.groups[i],level}));
 const m={...fixed.map,groups,focus:+range.value,watch:Math.min(3,+range.value)};
 return {...fixed,...d,map:m}
}
function link(action){
 if(action.days){windowDays=action.days;draw();return}
 if(action.open){
   const m=dataNow().map, a=m.areas.find(a=>a.rid===action.pair[0]);
   viewState.pair=action.pair;
   $('#keyword').value=a.name;$('#level').value='*';tabs[0].click()
 }
}
function table(){
 const m=dataNow().map,level=$('#level').value,search=$('#keyword').value.trim().toLowerCase();
 const list=m.groups.map(g=>({...g,a:m.areas.find(a=>a.rid===g.rid)}))
  .filter(g=>(level==='*'||(level?g.level===level:['重点预警','关注'].includes(g.level)))&&[g.a.name,g.a.county,g.a.town,g.lead,g.fault,g.splitter].join(' ').toLowerCase().includes(search));
 const keys=['预警级别','小区/村','区县','故障类别','独立事件数','已识别账号','无账号事件','疑似原因（待核实）','分光器'];
 const row=g=>[g.level,g.a.name,g.a.county,g.fault,g.n,g.users,g.missing,g.lead,g.splitter];
 $('#rows').innerHTML=`<table><thead><tr>${keys.map(k=>'<th>'+k+'</th>').join('')}</tr></thead><tbody>${list.map(g=>`<tr tabindex="0"><td><span class="pill ${g.level==='重点预警'?'red':g.level==='关注'?'amber':''}">${g.level}</span></td>${row(g).slice(1).map(v=>`<td>${text(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
 const rows=[...document.querySelectorAll('#rows tbody tr')];
 $('#details').textContent='暂无匹配的片区，请调整预警级别或搜索词。';
 $('#summaryCsv').onclick=()=>r4save('片区汇总_'+m.dates[13]+'.csv',r4csv([keys,...list.map(row)]),'text/csv');
 $('#summaryCsv').disabled=!list.length;
 rows.forEach((el,i)=>{
   el.onclick=()=>{
     const g=list[i],proof=r4proof(m,g);
     rows.forEach(x=>x.setAttribute('aria-current',x===el));
     viewState.pair=r4pair(g);viewState.fault='';viewState.county='';
     $('#details').innerHTML=`<div class="r4"><div class="rcard" style="padding:18px">
        <div class="rflex"><h3>${text(g.a.name)} · ${text(g.fault)}</h3><button class="rlink" id="backToMap">返回风险地图 ${r4icon('arrow')}</button></div>
        <p>${text(g.a.grid)}　·　${proof.length} 条关联记录　·　${g.n} 起独立事件　·　已识别 ${g.users} 个账号　·　另有 ${g.missing} 起无账号　·　仅台账 ${g.manual} 起　·　原单户标记命中 ${g.repeat??'—'} 起</p>
        <div class="rrec"><b>整治建议</b>${text(g.action)}</div>${r4table(m.fields,proof)}
        <div class="rbuttons" style="margin-top:12px"><button class="rbtn rprimary" id="proofCsv">导出脱敏证据 CSV</button><button class="rbtn" id="proofReport">导出片区报告</button></div>
        </div></div>`;
     $('#proofCsv').onclick=()=>r4save(g.a.name+'_证据.csv',r4csv([m.fields,...proof]),'text/csv');
     $('#proofReport').onclick=()=>r4download(m,g,g.a);
     $('#backToMap').onclick=()=>{mode=1;tabs[1].click()}
   };
   el.onkeydown=ev=>{if(ev.key==='Enter')el.click()}
 });
 if(rows.length)rows[Math.max(0,list.findIndex(g=>r4match(g,viewState.pair)))].click()
}
function showTable(rows){
 if(!rows.length)return '<p>当前无数据</p>';
 let cols=Object.keys(rows[0]);
 return '<div class="scroll"><table class="audit"><thead><tr>'+cols.map(x=>'<th>'+text(x)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+cols.map(c=>'<td>'+text(r[c])+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
}
function infer(){
 let counts=new Map(),unsure=false;
 for(let [src,w] of [[$('#reason').value,1],[$('#stage').value,$('#reason').value?.length?.valueOf()?0.55:1]]){
  for(let part of src.slice(0,512).split(/[。；，,;\n]|但是|而是|实际为|确认是/)){
   if(/排除|否认|不是|并非|未发现|没有|未见|无关|尚未确定|无法判断|未核实|不确定/.test(part)){unsure=true;continue}
   let gram=new Map();
   for(let segment of part.toLowerCase().match(/[a-z0-9一-龥]+/g)||[]){
    for(let n of [2,3])for(let i=0;i<=segment.length-n;i++){
     const k=segment.slice(i,i+n);if(Object.hasOwn(idf,k))gram.set(k,(gram.get(k)||0)+1)
    }
   }
   for(let [k,n] of gram)counts.set(k,(counts.get(k)||0)+w*(1+Math.log(n))*idf[k]);
  }
 }
 const norm=Math.hypot(...counts.values())||1;
 let scores=Object.entries(centers).map(([name,v])=>{
  const terms=Array.from(counts).filter(([k])=>Object.hasOwn(v,k)).map(([k,f])=>[k,f*v[k]/norm]).sort((a,b)=>b[1]-a[1]);
  return {name,score:terms.reduce((s,p)=>s+p[1],0),terms};
 }).sort((a,b)=>b.score-a.score);
 let r=scores[0],ok=r.score>=.18&&r.score-scores[1].score>=.05&&r.terms.length>=2;
 $('#prediction').innerHTML='<b>'+text(ok?r.name:'待人工研判')+'</b><p>建议类别　'+text(ok?categories[r.name]:'—')+'　 · 　相似度 '+r.score.toFixed(3)+'</p><p>'+text(ok?(unsure?'含否定或不确定表述，需复核 · ':'')+r.terms.slice(0,4).map(t=>t[0]).join('、'):'线索不足或类别接近')+'</p>'
}
function render(d){
 let host=$('#panel'),a=d.stats;
 document.querySelectorAll('#modes button').forEach((b,i)=>b.classList.toggle('on',modeId(b,i)===mode));
 if(mode===0){
  host.innerHTML=d.storyline+'<div class="grid analysis-pair"><div class="st-key-chart"><div class="charthead"><b>同类障碍 · 重点片区与高频组合</b><span>独立事件数 / 起</span></div><div id="fig4" class="fig"></div></div><div class="st-key-toplist"><div class="charthead"><b>疑似原因变化</b><span>按增量排序 · 需核实</span></div>'+d.reason+'</div></div>'+
    '<div class="st-key-types">'+d.category+'<div class="fig" id="fig1"></div></div>'+
    '<div class="st-key-spotlight">'+d.priority+'</div><p class="hint">统计日 '+a.last+' · 当日 '+a.today+' 起。上期为前 '+a.days+' 天，上月同期按相应截止日回看 '+a.days+' 天。未覆盖的窗口不作对比。</p>';
  plot(4,d.top);
  plot(1,d.bar);
 }else if(mode===1){
  host.innerHTML='<div class="r4"></div>';
  unmount=mountRadar(host.firstElementChild,d.map,viewState,link);
 }else if(mode===2){
  host.innerHTML='<div class="st-key-changes"><select id="dimension">'+Object.keys(a.dims).map(k=>'<option>'+text(k)+'</option>').join('')+'</select><p class="hint">本期 '+a.periods[0]+'　/　上期 '+a.periods[1]+'　/　上月同期 '+a.periods[3]+'</p><div id="diff"></div><p class="hint">连续三期上升指三个等长窗口依次上升。明显增加指本期至少 3 起、净增至少 2 起且增幅至少 30%。未映射网格按原样显示。</p></div>';
  const redraw=()=>$('#diff').innerHTML=showTable(a.dims[$('#dimension').value]);$('#dimension').onchange=redraw;redraw();
 }else if(mode===3){
  host.innerHTML='<div class="st-key-nlp"><h3>离线文本研判</h3><p class="hint">中文字符 TF-IDF 最近类别中心模型 · 合成例句训练。相似度不是概率，仅用于辅助复核。</p><div class="grid"><div>处理人核实记录<input id="reason" maxlength="512" value="植保飞行器扫到架空线缆，入户皮线受损">阶段汇报<input id="stage" maxlength="512" value="村口农田作业后断网"></div><div class="report-note" id="prediction"></div></div><p class="hint">输入上方描述可实时试算。下表是本期独立事件的离线分析结果。</p>'+showTable(a.models)+'</div>';
  $('#reason').oninput=infer;$('#stage').oninput=infer;infer()
 }else if(mode===5){
  const mobile=phoneTemplate.replace('__PHONE_DATA__',()=>JSON.stringify(d.phone).replaceAll('<','\\u003c'));
  host.innerHTML='<div class="phone-panel"><iframe title="手机端只读预览" sandbox="allow-scripts"></iframe><div class="phone-info">'+
   '<div class="phone-kicker">手机简报　/　只读预览</div><h2>把重点片区发给巡检负责人</h2>'+
   '<p class="hint">'+text(d.map.source)+'　·　'+text(a.periods[0])+'　·　同类满 '+d.phone.focus+' 起重点</p>'+
   '<div class="phone-block"><h3>导出独立简报</h3><p>包含全区频次、预警地图和分类统计。点地图或片区清单可看详情，不含账号、处理人和工单原文。</p>'+
   '<button class="action" id="savePhone">下载手机简报 HTML</button></div>'+
   '<div class="phone-block"><h3>同一局域网扫码</h3><p>双击「启动演示.bat」，在「智能研判与趋势 → 手机简报」选择对应样本和周期，点击「开启扫码查看」。二维码 10 分钟后失效。</p>'+
   '<p class="hint">当前离线文件不会开启网络服务。电脑和手机无需接入互联网。</p></div></div></div>';
  $('.phone-panel iframe').srcdoc=mobile;
  $('#savePhone').onclick=()=>r4save('片区简报_'+a.last+'_'+a.days+'天.html',mobile,'text/html');
 }else{
  host.innerHTML='<div class="st-key-reports"><div class="brief-tools"><select id="period" aria-label="输出周期"><option value="daily">每日研判</option><option value="week">周期报告</option></select><button class="action" id="download">下载报告</button><button class="action" id="print">打印 / 另存 PDF</button></div><article class="brief"></article></div>';
  const refresh=()=>{$('.brief').innerHTML=d.briefs[$('#period').value]+d.comparisonTables};
  $('#period').onchange=refresh;refresh();$('#print').onclick=()=>window.print();
  $('#download').onclick=()=>{
   const period=$('#period').value;
   const report='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'
      +text(d[period][0])+'</title>'+$('#rd-type').outerHTML+'</head><body class="report-doc">'+$('.brief').outerHTML+'</body></html>';
   r4save('区域研判_'+a.last+'_'+period+'.html',report,'text/html')
  }
 }
}
const modeId=(b,i)=>b.dataset.view===undefined?i:+b.dataset.view;
document.querySelectorAll('#modes button').forEach((b,i)=>b.onclick=()=>{mode=modeId(b,i);draw()});
$('#dataset').onchange=()=>{viewState={};$('#keyword').value='';$('#level').value='';draw()};
function draw(){
 if(unmount){unmount();unmount=null}
 const d=dataNow();$('#head').innerHTML=d.head;$('#kpis').innerHTML=d.deck;
 $('output').textContent=range.value+' 起';
 if(current===0)table();
 if(current===1)render(d);
 if(current===2){$('#scores').innerHTML=d.scores;$('#history').innerHTML=d.history;$('#title3').innerHTML=d.replayTitle||'';plot(3,d.replay)}
 if(current===3){
   $('#review').innerHTML=`<div class="st-key-checkpanel"><div class="part">人工复核 · ${text(d.map.source)}</div>
   <div class="phone-steps"><div><b>已有工单 · 原因待核实 ${d.missingReasons} 条</b><p>询问一线处理人，在原工单回填核实结果。保留原始记录，不新增报障。</p></div><div><b>未生成工单 · 线下补录</b><p>登记片区、发生时间和师傅口述的原因，与系统工单一起去重。</p></div></div>
   <p class="hint">归属或分类待核实 ${d.pending.length} 条。此处仅检索模拟记录。回填、人工校正、拆分和补录请使用完整版。</p>
   <div class="filter"><input type="search" aria-label="搜索待核实记录" placeholder="检索编号、类别或脱敏地点" id="reviewSearch"></div>
   <div id="reviewTable"></div></div>`;
   const update=()=>{$('#reviewTable').innerHTML=showTable(d.pending.filter(x=>Object.values(x).join(' ').includes($('#reviewSearch').value.trim())))};
   $('#reviewSearch').oninput=update;update()
 }
 if(current===4){
   $('#imports').innerHTML=`<div class="st-key-importpanel"><div class="part">Excel 导入与审计 · ${text(d.map.source)}</div>
   <p><button class="go-week" id="importAgain">导入 Excel 并分析</button></p>
   <p class="hint">统计员从内网导出并预处理 Excel，在电脑端核对授权、脱敏和字段映射后导入。此处只读展示样本，实际导入请使用完整版。</p>${showTable(d.audit)}
   <p><button class="action" id="auditCsv">下载批次审计 CSV</button></p></div>`;
   $('#importAgain').onclick=showWeek;
   $('#auditCsv').onclick=()=>r4save('批次审计.csv',r4csv([Object.keys(d.audit[0]),...d.audit.map(Object.values)]),'text/csv')
 }
}
function tune(open){panel.hidden=!open;$('.tune').setAttribute('aria-expanded',open)}
const intakeDialog=$('#weekDialog');
function showWeek(){tune(false);intakeDialog.showModal()}
$('#beginWeek').onclick=showWeek;
$('#closeWeek').onclick=()=>intakeDialog.close();
intakeDialog.onclick=e=>{if(e.target===intakeDialog&&e.target.matches(':not(:hover)'))intakeDialog.close()};
$('#sampleWeek').onclick=()=>{
 intakeDialog.close();range.value=5;windowDays=7;mode=1;viewState={};
 $('#dataset').value='2';$('#keyword').value='';$('#level').value='';
 tabs[1].click();window.scrollTo(0,0)
};
$('#saveWeek').onclick=()=>{
 const book=Uint8Array.from(atob(weekBook),ch=>ch.charCodeAt(0));
 const url=URL.createObjectURL(new Blob([book],{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}));
 const a=document.createElement('a');a.href=url;a.download='01_系统工单.xlsx';a.click();
 setTimeout(()=>URL.revokeObjectURL(url),5000);
};
$('.tune').onclick=()=>tune(panel.hidden);$('.close').onclick=()=>tune(false);
document.addEventListener('keydown',e=>{if(e.key==='Escape')tune(false)});
$('#reset').onclick=()=>{range.value=5;windowDays=7;viewState={};draw()};
tabs.forEach((b,i)=>b.onclick=()=>{current=i;tune(false);pages.forEach((p,j)=>{p.hidden=j!==i;tabs[j].setAttribute('aria-pressed',j===i)});draw()});
range.oninput=draw;$('#keyword').oninput=table;$('#level').onchange=table;
$('#restoreRows').onclick=()=>{$('#level').value='';$('#keyword').value='';table()};
draw();
