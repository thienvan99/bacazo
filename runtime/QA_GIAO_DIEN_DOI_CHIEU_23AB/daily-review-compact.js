'use strict';
(()=>{
const $=id=>document.getElementById(id);let page=1,token='',seq=0,view='match',current=null,leagueEpoch=0,sortKey='home',sortDir='desc';
const labels={WAIT_RESULT:'Chờ kết quả',WAIT_RESULT_VERIFICATION:'Chờ xác minh kết quả',WAIT_RESULT_CONFLICT:'Kết quả xung đột',NO_PREDICTION:'Thiếu dự báo hợp lệ',EXCLUDED:'Loại khỏi mẫu',REVIEWED_FINAL_90:'Đã đối chiếu 90 phút',NO_LOCK_RECORDED:'Không có kỳ khóa đã lưu',WAIT_LOCK:'Chờ khóa',WAIT_REPORT:'Chờ báo cáo',SUMMARY:'Tổng kết',IN_PROGRESS:'Đang theo dõi'};
const element=(tag,text='',cls='')=>{const n=document.createElement(tag);n.textContent=String(text??'—');if(cls)n.className=cls;return n;};
function table(id,headers,rows){const t=element('table');const h=t.createTHead().insertRow();headers.forEach(x=>h.append(element('th',x)));const b=t.createTBody();rows.forEach(r=>{const tr=b.insertRow();r.forEach(x=>tr.append(element('td',x)));});$(id).replaceChildren(t);}
function options(id,values,label){const el=$(id),saved=el.value;el.replaceChildren(element('option',label));el.firstChild.value='all';for(const v of values){const o=element('option',labels[v]||v);o.value=v;el.append(o);}if([...el.options].some(o=>o.value===saved))el.value=saved;}
const pct=(x,n)=>n?`${(100*x/n).toFixed(1)}%`:'—';
const metric=(x,n)=>n?`${x}/${n} (${pct(x,n)})`:'Chưa có mẫu';
function summary(t){const stats=[['Số trận có dự báo lưu',t.locked],['Có dự báo',t.with_prediction],['Đã đối chiếu',t.scored],['Chờ / thiếu dữ liệu',t.pending+t.no_prediction]];$('summary').replaceChildren(...stats.map(([label,value])=>{const s=element('div','','dr-stat');s.append(element('span',label),element('strong',value));return s;}));$('metrics').replaceChildren(...[['Đúng 1X2',t.correct_1x2],['Đúng Top 1',t.top1],['Đúng Top 3',t.top3]].map(([label,value])=>{const m=element('div','','dr-metric'),p=element('progress');p.max=t.scored||1;p.value=t.scored?value:0;p.setAttribute('aria-label',label);m.append(element('span',label),element('strong',pct(value,t.scored)),element('small',`${value}/${t.scored} trận`),p);return m;}));$('extra-metrics').textContent=`Loại: ${t.excluded} · Thiếu dự báo: ${t.no_prediction} · Đúng Top 2: ${metric(t.top2,t.scored)} · Brier: ${t.brier?.toFixed(4)??'—'} · Log Loss: ${t.log_loss?.toFixed(4)??'—'}`;}
// UTC/offset -> Vietnam date and clock, independent of PC timezone.
function timeLabel(s){if(typeof s!=='string'||!/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|[+-](?:(?:0\d|1[0-3]):[0-5]\d|14:00))$/.test(s)||s.endsWith('-00:00'))return 'Chưa có giờ đấu xác minh';const d=new Date(s);if(!Number.isFinite(d.getTime()))return 'Chưa có giờ đấu xác minh';const v=new Date(d.getTime()+7*3600000).toISOString();return v.slice(0,10)+' · '+v.slice(11,16);}
function modelScoreline(name,scores,rank){
  const box=element('div','','dr-scoreline-model');
  box.append(element('strong',name,'owner-scoreline-inline-label'));
  if(!Array.isArray(scores)||!scores.length){
    box.append(element('span','Chưa có bản lưu','owner-scoreline-inline-empty'));
    return box;
  }
  scores.forEach((score,i)=>{
    const chip=element('span','','owner-scoreline-inline-chip'+(i===0?' owner-scoreline-inline-top':''));
    chip.append(element('small','KB '+(i+1)),element('strong',score.replace(/\s*[-–]\s*/g,' – ')));
    box.append(chip);
  });
  if(Number.isInteger(rank))box.append(element('small',rank?'Đúng KB '+rank:'Trượt cả 3',rank?'dr-good':'dr-bad'));
  return box;
}
function matchTable(rows){
  const wrap=element('div','','dr-forecast-scroll');
  const t=element('table','','simple-table owner-fixtures dr-forecast-table');
  const head=t.createTHead().insertRow();
  for(const [label,key] of [['Giải',null],['Ngày / giờ VN','date'],['Trận',null],['Chủ nhà','home'],['Hòa','draw'],['Khách','away'],['Kết quả thật',null]]){
    const th=element('th');th.scope='col';head.append(th);
    if(!key){th.textContent=label;continue;}
    const active=sortKey===key;th.setAttribute('aria-sort',active?(sortDir==='asc'?'ascending':'descending'):'none');
    const btn=element('button',label+' '+(active?(sortDir==='asc'?'↑':'↓'):'↕'),'owner-sort-button'+(active?' owner-sort-active':''));
    btn.type='button';btn.setAttribute('aria-label','Sắp xếp '+label);
    btn.onclick=()=>{sortDir=active?(sortDir==='asc'?'desc':'asc'):key==='date'?'asc':'desc';sortKey=key;refresh();};th.append(btn);
  }
  for(const x of rows){
    const body=t.createTBody(),tr=body.insertRow();tr.className='dr-forecast-main';
    const reviewed=x.status==='REVIEWED_FINAL_90';
    const probs=x.has_prediction?x.prediction_probabilities:null;
    const keys=['home_win','draw','away_win'];
    const maximum=probs?Math.max(...keys.map(k=>probs[k])):null;
    const status=labels[x.status]||x.status;
    tr.append(element('td',x.league),element('td',timeLabel(x.kickoff_utc)),element('td',x.home+' – '+x.away,'dr-fixture-name'));
    tr.title=[status,x.reason,x.quality==='WARNING'?'Cảnh báo chất lượng dữ liệu':''].filter(Boolean).join(' · ');
    for(const k of keys){const v=probs?.[k],td=element('td','','owner-prob-cell');td.append(element('span',Number.isFinite(v)?(v*100).toFixed(2)+'%':'—','owner-prob-chip'+(Number.isFinite(v)&&v===maximum?' owner-max':'')));tr.append(td);}
    const actual=reviewed&&Array.isArray(x.score90)&&x.score90.length===2&&x.score90.every(v=>Number.isInteger(v)&&v>=0)?x.score90:null;
    const outcome=actual?(actual[0]>actual[1]?'Chủ nhà thắng':actual[0]<actual[1]?'Khách thắng':'Hòa'):status;
    const verdict=actual&&typeof x.correct_1x2==='boolean'?' – '+(x.correct_1x2?'Đúng':'Sai'):'';
    tr.append(element('td',outcome+verdict,'dr-result-cell '+(verdict?(x.correct_1x2?'dr-good':'dr-bad'):'')));
    const sr=body.insertRow();sr.className='owner-scoreline-row';const sc=sr.insertCell();sc.colSpan=6;
    const line=element('div','','dr-scoreline-models');
    line.append(modelScoreline('R41',x.prediction_top3),modelScoreline('DựBáo2',x.prediction2_top3,x.prediction2_rank));
    sc.append(line);const ac=sr.insertCell();ac.className='dr-result-cell';ac.append(element('strong',actual?actual.join(' – '):'—','dr-real-score'));
    const sources=reviewed&&Array.isArray(x.result_sources)?x.result_sources:[];
    if(sources.length)ac.append(element('small',sources.join(' + ')+(x.result_verification==='ESPN_FINAL90_SDB_NOT_FOUND_QA'?' · 1 nguồn QA':''),'dr-result-source'));
  }
  wrap.append(t);return wrap;
}
function query(p=page,league=$('league').value){const q=new URLSearchParams({days:$('days').value,league,status:$('status').value,quality:$('quality').value,page:String(p),sort:sortKey+'_'+sortDir});if($('end').value)q.set('end',$('end').value);return q;}
async function read(q,t){const r=await fetch('/api/daily-review?'+q,{headers:{'X-Bacazo-Token':t},cache:'no-store'});if(!r.ok)throw Error('READ_FAILED');return r.json();}
function leagueCard(name,t){const c=element('article','','dr-match');c.append(element('p',name,'dr-league-title'),element('p',`${t.locked} trận có dự báo lưu · ${t.scored} đã đối chiếu · ${t.pending+t.no_prediction} chờ / thiếu · ${t.excluded} loại`,'dr-muted'));const grid=element('div','','dr-league-grid');for(const [label,v] of [['Đúng 1X2',t.correct_1x2],['Đúng Top 1',t.top1],['Đúng Top 3',t.top3]]){const cell=element('div',label);cell.append(element('strong',pct(v,t.scored)),element('span',`${v}/${t.scored} trận`));grid.append(cell);}c.append(grid);return c;}
async function showLeagues(){const id=++leagueEpoch,d=current;if(!d||view!=='league')return;const target=$('league-rows');target.replaceChildren(element('p','Đang đọc thống kê theo giải...','dr-empty'));const selected=$('league').value;if(selected!=='all'){target.replaceChildren(leagueCard(selected,d.totals));return;}const base=query(1),capturedToken=token;try{const cards=[];for(let i=0;i<d.leagues.length;i+=4){if(id!==leagueEpoch||view!=='league')return;const names=d.leagues.slice(i,i+4);const batch=await Promise.all(names.map(async name=>{const q=new URLSearchParams(base);q.set('league',name);return [name,(await read(q,capturedToken)).totals];}));if(id!==leagueEpoch||view!=='league')return;for(const [name,t] of batch)if(t.locked)cards.push(leagueCard(name,t));}if(id===leagueEpoch&&view==='league')target.replaceChildren(...(cards.length?cards:[element('p','Chưa có trận có dự báo lưu trong kỳ đã chọn.','dr-empty')]));}catch(e){if(id===leagueEpoch)target.replaceChildren(element('p','Không thể đọc thống kê theo giải.','dr-empty'));}}
function setView(v){view=v;++leagueEpoch;$('match-tab').setAttribute('aria-pressed',String(v==='match'));$('league-tab').setAttribute('aria-pressed',String(v==='league'));$('match-panel').hidden=v!=='match';$('league-panel').hidden=v!=='league';if(v==='league')showLeagues();}
async function load(){const request=++seq;++leagueEpoch;current=null;$('result').hidden=true;$('notice').textContent='Đang đọc báo cáo...';try{const state=await fetch('/api/daily-review/session',{cache:'no-store'});if(!state.ok)throw Error();const s=await state.json();if(!s.online||!s.instance)throw Error();const d=await read(query(),s.instance);if(request!==seq)return;token=s.instance;current=d;options('league',d.leagues,'Tất cả giải');if(!$('end').value&&d.periods.length)$('end').value=d.periods[0].period_id;const end=$('end').value;$('period-label').textContent=`Báo cáo ${$('days').value} ngày · ${end||'—'} · GMT+7`;$('notice').textContent=`Kho: ${d.storage.status}; ${d.storage.last_error||'không báo lỗi'}; lịch sử bổ sung: ${d.history_added_count}. Không có kỳ khóa không đồng nghĩa không có trận.`;summary(d.totals);table('periods',['Kỳ','Trạng thái','Số khóa','Thiếu giờ đấu','Số nguồn'],d.periods.map(p=>[p.period_id,labels[p.status]||p.status,p.locked_count,p.unknown_time_count,p.source_count]));$('rows').replaceChildren(...(d.rows.length?[matchTable(d.rows)]:[element('p','Chưa có trận phù hợp trong kỳ đã chọn.','dr-empty')]));table('audit',['Giờ UTC','Sự kiện'],d.audit_events.map(x=>[x.created_utc,x.event]));$('page').textContent=`Trang ${d.page} · ${d.row_count} dòng`;$('previous').disabled=d.page<=1;$('next').disabled=d.page*d.page_size>=d.row_count;$('result').hidden=false;if(view==='league')showLeagues();}catch(e){if(request===seq){$('result').hidden=true;$('notice').textContent='Không thể đọc DAILY REVIEW: kiểm tra quyền Owner, kho SQLite và tình trạng WebApp.';}}}
function refresh(){page=1;load();}
options('status',Object.keys(labels).slice(0,6),'Tất cả trạng thái');document.querySelectorAll('[data-days]').forEach(b=>b.addEventListener('click',()=>{$('days').value=b.dataset.days;document.querySelectorAll('[data-days]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));refresh();}));['end','league','quality','status'].forEach(id=>$(id).addEventListener('change',refresh));$('filters').addEventListener('submit',e=>{e.preventDefault();refresh();});$('match-tab').addEventListener('click',()=>setView('match'));$('league-tab').addEventListener('click',()=>setView('league'));$('previous').addEventListener('click',()=>{if(page>1){page--;load();}});$('next').addEventListener('click',()=>{page++;load();});load();setInterval(()=>{if(!document.hidden)load();},120000);
})();
