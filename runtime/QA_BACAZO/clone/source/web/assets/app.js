(()=>{'use strict';
const $=id=>document.getElementById(id), names={'tong-quan':'Trang chủ (Dự báo)','du-bao':'Dự đoán','danh-gia':'Hiệu suất mô hình','lich-thi-dau':'Lịch thi đấu','ket-qua':'Kết quả','bao-cao':'Báo cáo','he-thong':'Hệ thống'};
const leagues={en:'Premier League',es:'La Liga',de:'Bundesliga',it:'Serie A',fr:'Ligue 1',nl:'Eredivisie',pt:'Primeira Liga','en.2':'Championship','de.2':'2. Bundesliga','it.2':'Serie B'};
const modelLeagues={'en.1':'Premier League','es.1':'La Liga','de.1':'Bundesliga','it.1':'Serie A','fr.1':'Ligue 1','nl.1':'Eredivisie','pt.1':'Primeira Liga','en.2':'Championship','de.2':'2. Bundesliga','it.2':'Serie B','en.3':'League One','en.4':'League Two','es.2':'Segunda División','fr.2':'Ligue 2','at.1':'Austrian Bundesliga','at.2':'Austrian 2. Liga','be.1':'First Division A','ch.1':'Swiss Super League','sco.1':'Scottish Premiership','tr.1':'Süper Lig'};
const ownerModelCode=code=>({en:'en.1',es:'es.1',de:'de.1',it:'it.1',fr:'fr.1'}[code]||code);
const ownerLeagueLabel=code=>modelLeagues[ownerModelCode(code)]||leagues[code]||state?.model_league_coverage?.[ownerModelCode(code)]?.name||code;
let mutationBusy=false,syncRequired=false;let route=location.hash==='#ket-qua'?'ket-qua':'tong-quan',state=null,disconnected=false,archiveView=null,archiveMessage='',archiveBusy=false,scheduleView=null,scheduleMessage='';
const dateFilter={mode:'today',day:''};
// DATE_FILTER_START
// Calendar day arithmetic, independent of PC timezone.
const ictDay=(instant=new Date())=>new Date(instant.getTime()+7*3600000).toISOString().slice(0,10);
// Strict offset-bearing instant only; never parse a bare local timestamp as UTC.
function kickoffIct(s){if(typeof s!=='string'||!/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|[+-](?:(?:0\d|1[0-3]):[0-5]\d|14:00))$/.test(s)||s.endsWith('-00:00'))return null;const d=new Date(s);if(!Number.isFinite(d.getTime()))return null;const v=new Date(d.getTime()+7*3600000).toISOString();return {day:v.slice(0,10),clock:v.slice(11,16)};}
function ictStamp(s){const v=kickoffIct(s);return v?v.day.split('-').reverse().join('/')+' '+v.clock+' ICT':'Chưa xác minh giờ';}
const addDay=(day,n)=>{const d=new Date(day+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10);};
function fixtureDay(f){
 if('calendar_kind' in f){if(f.calendar_kind==='CONFLICT'||f.calendar_kind==='INACTIVE'||f.calendar_kind==='UNKNOWN')return f.date;const v=kickoffIct(f.calendar_kickoff_utc);return v?.day||f.calendar_date_ict||f.date;}
 if('kickoff_utc' in f)return (f.time_status!=='CONFLICT'&&kickoffIct(f.kickoff_utc)?.day)||f.date;
 const t=f.source_time_raw;
 if(typeof t==='string'&&/^(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))$/.test(t)&&!t.endsWith('-00:00')){
  const instant=new Date(f.date+'T'+t);if(Number.isFinite(instant.getTime()))return ictDay(instant);
 }
 return f.date; // Source date only; no invented time or timezone.
}
function dateRange(filter,today){
 if(filter.mode==='tomorrow'){const d=addDay(today,1);return [d,d];}
 if(filter.mode==='week')return [today,addDay(today,6)];
 if(filter.mode==='custom'&&filter.day)return [filter.day,filter.day];
 return [today,today];
}
function matchesDate(f,range){const d=fixtureDay(f);return d>=range[0]&&d<=range[1];}
function fixtureClock(f){
 if('calendar_kind' in f){
  if(f.calendar_kind==='INACTIVE')return 'Lịch chưa hiệu lực';
  if(f.calendar_kind==='CONFLICT')return 'Giờ mâu thuẫn';
  const verified=kickoffIct(f.calendar_kickoff_utc);
  const clock=verified?.clock||f.calendar_time_ict?.slice(0,5);
  if(clock)return clock+(f.calendar_kind==='LOCAL_ASSUMPTION'?' (tham khảo)':f.calendar_kind==='SUPPLEMENTED'?' (bổ sung)':' (offset nguồn)');
  return f.source_time_raw?'Chưa rõ múi giờ':'Chưa có giờ';
 }
 if('kickoff_utc' in f)return (f.time_status!=='CONFLICT'&&kickoffIct(f.kickoff_utc)?.clock)||'Chưa xác minh';
 const t=f.source_time_raw;
 if(typeof t==='string'&&/^(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))$/.test(t)&&!t.endsWith('-00:00')){const d=new Date(f.date+'T'+t);if(Number.isFinite(d.getTime()))return new Date(d.getTime()+7*3600000).toISOString().slice(11,16);}
 return 'Chưa xác minh';
}
function timeLabel(f){if('calendar_kind' in f){const k=f.calendar_kind;if(k==='LOCAL_ASSUMPTION')return 'Tham khảo: giả định giờ địa phương '+f.calendar_zone+'; chưa xác minh múi giờ nguồn';if(k==='SUPPLEMENTED')return 'Chứng cứ bổ sung; chưa xác minh độc lập';if(k==='SOURCE_OFFSET')return 'Offset nguồn; chưa xác minh độc lập';if(k==='CONFLICT')return 'Hai nguồn mâu thuẫn; dùng ngày nguồn';if(k==='INACTIVE')return 'Lịch hoãn, hủy hoặc trạng thái chưa rõ; dùng ngày nguồn';return 'Ngày nguồn; '+(f.source_time_raw?'chưa rõ múi giờ':'chưa có giờ');}return f.time_status==='CONFLICT'?'Hai nguồn mâu thuẫn':f.time_status==='SUPPLEMENTED'?'Giờ bổ sung (chưa xác minh độc lập)':f.time_status==='SOURCE_OFFSET'?'Offset nguồn (chưa xác minh độc lập)':fixtureClock(f)==='Chưa xác minh'?'Ngày nguồn; chưa rõ giờ/múi giờ':'Offset nguồn (chưa xác minh độc lập)';}
// DATE_FILTER_END
const displayDay=d=>d.split('-').reverse().join('/');

const simulation={season:'2026-27',league:'en',reference:'2026-11-14'};
let toastTimer;
function notify(message){const t=$('toast');t.textContent=message;t.classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.classList.remove('show'),8000);} 
const e=(tag,text,parent,cls)=>{const n=document.createElement(tag);if(text!==null)n.textContent=text;if(cls)n.className=cls;if(parent)parent.append(n);return n;};
function table(parent,headers,rows,empty='Chưa có dữ liệu thử'){const wrap=e('div',null,parent,'clean-table'),t=e('table',null,wrap,'simple-table'),hd=e('thead',null,t),tr=e('tr',null,hd);headers.forEach(x=>e('th',x,tr));const body=e('tbody',null,t);if(!rows.length){const c=e('td',empty,e('tr',null,body));c.colSpan=headers.length;}else rows.forEach(r=>{let tr=e('tr',null,body);r.forEach(x=>e('td',String(x??'—'),tr));});}
function field(form,label,type,value){const l=e('label',label,form,'offline-field'),i=e('input',null,l);i.type=type;if(value)i.value=value;return i;}
function selectLeague(form){const l=e('label','Giải đấu',form,'offline-field'),sel=e('select',null,l);Object.entries(leagues).forEach(([k,v])=>{let o=e('option',v,sel);o.value=k;});return sel;}
async function request(path,opt){const c=new AbortController(),timer=setTimeout(()=>c.abort(),20000);try{const r=await fetch(path,{...opt,signal:c.signal,cache:'no-store'});const d=await r.json();if(!r.ok){const err=Error(d.error||'Yêu cầu lỗi');err.status=r.status;err.payload=d;throw err;}return d;}finally{clearTimeout(timer);}}
let syncGeneration=0,readIssued=0,requiredHead=null,uncertainAck=false;
let outcomeSelection=0,outcomeGrant=null;
function invalidateOutcome(){outcomeSelection++;outcomeGrant=null;}
const branchKey=x=>x?JSON.stringify([x.store_id,x.epoch]):'';
const contextKey=x=>x?JSON.stringify([x.instance,x.store_id,x.epoch]):'';
const validCP=cp=>Array.isArray(cp)&&cp.length===2&&Number.isSafeInteger(cp[0])&&cp[0]>=0&&typeof cp[1]==='string'&&/^[a-f0-9]{64}$/.test(cp[1]);
const follows=(next,old)=>next[0]>old[0]||(next[0]===old[0]&&next[1]===old[1]);
async function refresh(preserve=false,mandatory=false){
 if(mutationBusy&&!mandatory)return false;
 const generation=syncGeneration,ticket=++readIssued,current=()=>generation===syncGeneration&&ticket===readIssued;
 try{
  const next=await request('/api/state');if(!current())return false;
  if(!['SYNTHETIC_ONLY_NOT_ADMITTED','ONLINE_PREVIEW_NOT_ADMITTED','LIVE_CAPTURE_VIEW_NOT_ADMITTED'].includes(next.scope)||typeof next.instance!=='string'||!next.instance)throw Error('scope/instance mismatch');
  const synthetic=next.scope==='SYNTHETIC_ONLY_NOT_ADMITTED';
  if(synthetic&&(next.build!=='BACAZO V1 · 3.1–3.4 DELTA7_4 · 3.8 CANDIDATE'||!validCP(next.checkpoint)||!['store_id','epoch'].every(k=>typeof next[k]==='string'&&/^[a-f0-9]{32}$/.test(next[k]))))throw Error('invalid projection identity');
  const changedContext=!!state&&contextKey(state)!==contextKey(next);
  if(synthetic&&state?.scope===next.scope&&branchKey(state)===branchKey(next)&&!follows(next.checkpoint,state.checkpoint))throw Error('checkpoint rollback/conflict');
  if(requiredHead&&branchKey(next)===requiredHead.branch&&!follows(next.checkpoint,requiredHead.cp))throw Error('checkpoint chưa đạt mốc xác nhận');
  if(changedContext){syncGeneration++;archiveView=null;archiveMessage='';scheduleView=null;scheduleMessage='';if(requiredHead||mutationBusy||uncertainAck)uncertainAck=true;requiredHead=null;notify('Đã đổi phiên/kho; không xác nhận thao tác trên phiên cũ.');}
  const changed=!state||changedContext||JSON.stringify(state.checkpoint)!==JSON.stringify(next.checkpoint)||state?.version!==next.version||state?.forecast_revision!==next.forecast_revision||state?.calendar_revision!==next.calendar_revision||state?.automatic_update?.status!==next.automatic_update?.status||disconnected||syncRequired||JSON.stringify(state?.reporting35?.error)!==JSON.stringify(next.reporting35?.error);
  if(changedContext||JSON.stringify(state?.checkpoint)!==JSON.stringify(next.checkpoint)||next.recovery_status!=='READY')invalidateOutcome();
  if(next.owner_live_view&&!state?.owner_live_view){dateFilter.mode='week';dateFilter.day='';}
  state=next;disconnected=false;syncRequired=synthetic&&next.recovery_status!=='READY';
  if(!syncRequired){requiredHead=null;if(uncertainAck){notify('Đã đọc lại kho; kết quả yêu cầu trước chưa xác nhận.');uncertainAck=false;}}
  if(!preserve||changed||syncRequired)render();return !syncRequired&&!changedContext;
 }catch(err){if(!current())return false;invalidateOutcome();disconnected=true;if(!state||state.scope==='SYNTHETIC_ONLY_NOT_ADMITTED')syncRequired=true;render();throw err;}
}
async function mutate(path,opt){
 if(mutationBusy||syncRequired||disconnected)throw Error('Cần đồng bộ trạng thái trước khi gửi lại.');
 if(path!=='/api/outcome-preflight')invalidateOutcome();else outcomeGrant=null;
 const initial=contextKey(state),initialBranch=branchKey(state);syncGeneration++;mutationBusy=true;syncRequired=true;requiredHead=null;render();let result,failure,readOK=false;
 try{result=await request(path,opt);}catch(err){failure=err;}
 const ack=result||failure?.payload;const ackContextMismatch=!!ack?.instance&&JSON.stringify([ack.instance,ack.store_id,ack.epoch])!==initial;if(ack&&!ackContextMismatch&&validCP(ack.checkpoint_after)){requiredHead={context:initial,branch:initialBranch,cp:ack.checkpoint_after};}
 if(failure&&(!ack||ack.accepted==null||ack.recovery_status==='RECOVERY_REQUIRED'))uncertainAck=true;
 if(ackContextMismatch)uncertainAck=true;
 try{readOK=await refresh(false,true);}catch(err){/* refresh owns stale state */}
 finally{mutationBusy=false;render();}
 if(failure){if(!ack||ack.accepted==null)throw Error('Không nhận được xác nhận yêu cầu; '+(readOK?'đã đọc lại kho, kết quả yêu cầu trước chưa xác nhận.':'cần đồng bộ chỉ đọc.'));throw failure;}
 if(!readOK||syncRequired||ackContextMismatch)throw Error('Chưa xác nhận trạng thái sau yêu cầu; hãy đồng bộ trước khi gửi lại.');
 return result;
}
async function preflightManifest(chosen){
 if(mutationBusy||syncRequired||disconnected)throw Error('Cần đồng bộ trạng thái trước khi kiểm manifest.');
 if(!chosen||!chosen.size||chosen.size>262144)throw Error('Manifest không hợp lệ');
 invalidateOutcome();const selected=outcomeSelection,ctx=contextKey(state),cp=JSON.stringify(state.checkpoint);
 const d=await mutate('/api/outcome-preflight',{method:'POST',headers:{'Content-Type':'application/json','X-Bacazo-Token':state.csrf},body:chosen});
 if(selected!==outcomeSelection||route!=='ket-qua'||ctx!==contextKey(state)||cp!==JSON.stringify(state.checkpoint)||syncRequired||mutationBusy||disconnected||state.recovery_status!=='READY'||d.accepted!==true||d.state_changed!==false||d.recovery_status!=='READY'||contextKey(d)!==ctx||JSON.stringify(d.checkpoint_before)!==cp||JSON.stringify(d.checkpoint_after)!==cp||JSON.stringify(d.checkpoint)!==cp||typeof d.receipt!=='string'||!d.receipt)throw Error('Manifest không còn khớp phiên/kho hiện tại; cần kiểm lại.');
 outcomeGrant={receipt:d.receipt,ctx,cp,selected,name:chosen.name};render();
}
function currentOutcomeGrant(){const g=outcomeGrant;return g&&g.selected===outcomeSelection&&route==='ket-qua'&&g.ctx===contextKey(state)&&g.cp===JSON.stringify(state.checkpoint)&&!syncRequired&&!mutationBusy&&!disconnected&&state.recovery_status==='READY'?g:null;}
async function fileB64(file){const a=new Uint8Array(await file.arrayBuffer());let chunks=[];for(let i=0;i<a.length;i+=16384)chunks.push(String.fromCharCode(...a.subarray(i,i+16384)));return btoa(chunks.join(''));}
const fmt=p=>p.map(n=>(n/1e7).toFixed(2)+'%').join(' / ');
function importPanel(parent){const panel=e('section',null,parent,'panel pad-panel');e('h2','Nhập lịch JSON giả — 3.1',panel);e('p','Chỉ file lịch giả TEST_, không chứa tỷ số/trạng thái. Ngày tham chiếu mặc định là ngày của fixture mẫu; chỉnh mốc cho từng lượt mô phỏng. Không phải giờ đáng tin cậy.',panel);
 const form=e('form',null,panel,'offline-form'),season=field(form,'Mùa giải','text',simulation.season),league=selectLeague(form),ref=field(form,'Ngày tham chiếu mô phỏng','date',simulation.reference),file=field(form,'File JSON','file'),tzfile=field(form,'Chứng cứ giờ TEST_ONLY (tùy chọn)','file');tzfile.accept='.json,application/json';file.accept='.json,application/json';file.required=true;league.value=simulation.league;season.required=true;ref.required=true;ref.min='2026-09-21';[[season,'season'],[league,'league'],[ref,'reference']].forEach(([el,k])=>el.addEventListener('change',()=>simulation[k]=el.value));
 const btn=e('button','Nhập → tính M0b → khóa dự báo',form,'secondary-btn');btn.type='submit';const status=e('p','',panel);status.setAttribute('role','status');
 form.addEventListener('submit',async ev=>{ev.preventDefault();btn.disabled=true;try{if(!file.files[0]||file.files[0].size>4194304)throw Error('File không hợp lệ hoặc quá 4 MiB');const headers={'Content-Type':'application/json','X-Bacazo-Token':state.csrf,'X-Season':season.value,'X-League':league.value,'X-Reference-Day':ref.value};let body=file.files[0];if(tzfile.files[0]){if(tzfile.files[0].size>2097152)throw Error('Chứng cứ quá lớn');headers['X-Import-Envelope']='KICKOFF_V1';body=JSON.stringify({schedule_base64:await fileB64(body),kickoff_base64:await fileB64(tzfile.files[0])});if(body.length>4194304)throw Error('Gói nhập quá lớn');}const d=await mutate('/api/import',{method:'POST',headers,body});notify(`Đã lưu ${d.added} dự báo thử. ${d.duplicate?'File trùng, không ghi lại.':''} Loại: ${(d.excluded||[]).length}`); }catch(err){notify(err.message);}finally{btn.disabled=syncRequired;}});
}
function outcomePanel(parent,ps){const panel=e('section',null,parent,'panel pad-panel');e('h2','Nhập kết quả giả riêng — sau khóa dự báo',panel);e('p','Chỉ kết quả TEST_ONLY, không Official90, không dùng để cải thiện mô hình. Tệp nhãn phải giữ riêng đến khi dự báo đã khóa.',panel);
 const form=e('form',null,panel,'offline-form'),manifest=field(form,'Manifest không nhãn do bên giữ kết quả chuẩn bị','file'),file=field(form,'File kết quả JSON giả','file'),b=e('button','Đối chiếu và lưu phiên bản',form,'secondary-btn'),msg=e('p','',panel);file.accept='.json,application/json';manifest.accept='.json,application/json';file.required=true;b.type='submit';const grant=currentOutcomeGrant();manifest.required=!grant;file.disabled=!grant;b.disabled=!grant;
 if(grant)msg.textContent='Manifest đã kiểm: '+grant.name+' — chỉ chọn file kết quả tương ứng.';
 const pre=e('button','Kiểm tra manifest trước khi chọn nhãn',form,'secondary-btn');pre.type='button';pre.disabled=!ps.length;pre.onclick=async()=>{const chosen=manifest.files[0];invalidateOutcome();file.disabled=true;b.disabled=true;file.value='';pre.disabled=true;try{await preflightManifest(chosen);notify('Đã kiểm manifest; bên giữ nhãn có thể chọn file kết quả.');}catch(err){notify(err.message);}finally{if(form.isConnected)pre.disabled=!ps.length;}};
 manifest.onchange=()=>{invalidateOutcome();manifest.required=true;file.disabled=true;b.disabled=true;file.value='';msg.textContent='';};
 if(!ps.length)msg.textContent='Chưa khóa forecast: không mở tệp nhãn.';
 form.onsubmit=async ev=>{ev.preventDefault();b.disabled=true;try{if(!file.files[0]||file.files[0].size>4194304)throw Error('File không hợp lệ');const g=currentOutcomeGrant();if(!form.isConnected||!g)throw Error('Cần preflight manifest mới');const d=await mutate('/api/outcomes',{method:'POST',headers:{'Content-Type':'application/json','X-Bacazo-Token':state.csrf,'X-Outcome-Receipt':g.receipt},body:file.files[0]});notify('Đã lưu '+d.added+' phiên bản kết quả thử.');}catch(err){notify(err.message);}finally{b.disabled=true;file.disabled=true;}};
 table(panel,['Fixture ID','Forecast ID','Trận','Phiên bản','Kickoff UTC','Kết quả hiện tại (ID)'],ps.map(p=>{const f=state.fixtures.find(x=>x.fixture_id===p.fixture_id),o=state.outcomes.find(x=>x.fixture_id===p.fixture_id);return [p.fixture_id,p.forecast_id,f.home+' – '+f.away,p.fixture_version,f.kickoff_utc,o?.outcome_id];}));}
function syntheticMetrics(parent){const m=state.metrics;if(!m){e('p','Chưa có đánh giá từ kho.',parent);return;}const fmt=x=>x==null?'UNKNOWN':Number(x).toFixed(4);e('p','Chỉ điểm thử synthetic; không tính vào cohort chính thức. Coverage toàn lịch UNKNOWN.',parent);table(parent,['Giải','Dự báo khóa','Đã chấm','Log Loss','Accuracy','Brier','Scored coverage','ECE'],[['Tổng',m],...Object.entries(state.by_league||{}).map(([k,v])=>[leagues[k],v])].map(([k,v])=>[k,v.N_forecast,v.n,fmt(v.log_loss),fmt(v.accuracy),fmt(v.brier),fmt(v.scored_coverage),fmt(v.mean_class_ece)]));const bins=Object.entries(m.class_calibration||{}).flatMap(([k,v])=>v.bins.map(b=>[k,b.lo+'–'+b.hi,b.n,fmt(b.mean_probability),fmt(b.observed_rate)]));table(parent,['Lớp','Khoảng','Số mẫu','Xác suất TB','Tỷ lệ thật giả lập'],bins);}
// The catalog is static research metadata, not a forecast or result projection.
let historyOpen=false,historyCatalog=null,historyLoading=false,historyError='';
async function loadHistoryCatalog(){
 if(historyLoading)return;
 historyLoading=true;historyError='';render();
 try{
  const d=await request('/api/history-catalog');
  if(d.schema!=='BACAZO_HISTORY_CATALOG_V1'||d.scope!=='RESEARCH_CATALOG_METADATA_ONLY'||d.admitted!==false||d.raw_read!==false||d.evaluation_run!==false||!Array.isArray(d.rows)||!d.totals)throw Error('Danh mục không đúng phạm vi');
  historyCatalog=d;
 }catch(err){historyCatalog=null;historyError='Không đọc được danh mục: '+err.message;}
 finally{historyLoading=false;if(route==='danh-gia')render();}
}
function historyCatalogPanel(parent){
 const panel=e('section',null,parent,'panel pad-panel');e('h2','Diễn giải dữ liệu lịch sử',panel);
 e('p','Danh mục nghiên cứu riêng. Chưa nhập lịch/kết quả thật, chưa chạy đánh giá hồi cứu, không tính vào hiệu suất dự báo đã khóa.',panel);
 const btn=e('button',historyOpen?'Đóng diễn giải':'Diễn giải',panel,'secondary-btn');btn.type='button';btn.setAttribute('aria-expanded',String(historyOpen));
 btn.onclick=()=>{historyOpen=!historyOpen;if(historyOpen&&!historyCatalog&&!historyLoading)loadHistoryCatalog();else render();};
 if(!historyOpen)return;
 if(historyLoading){e('p','Đang đọc danh mục cục bộ…',panel);return;}
 if(historyError){e('p',historyError,panel);const retry=e('button','Đọc lại danh mục',panel,'secondary-btn');retry.type='button';retry.onclick=()=>loadHistoryCatalog();return;}
 if(!historyCatalog)return;
 const d=historyCatalog; e('p','Chờ quyền nhập dữ liệu thật (KD-258). Nguồn: '+d.source,panel);
 table(panel,['Mùa','Giải','Tổng lịch','Có tỷ số theo danh mục','Chưa có tỷ số','Hủy'],d.rows.map(r=>[r.season,leagues[r.league]||r.league,r.total,r.scored_in_catalog,r.missing_in_catalog,r.canceled_in_catalog]).concat([['Tổng','5 giải',d.totals.total,d.totals.scored_in_catalog,d.totals.missing_in_catalog,d.totals.canceled_in_catalog]]));
 e('p','Các số trên là danh mục nguồn đã lập, không phải kết quả xác minh Official90, không phải số trận đã nhập hoặc chấm. M0b không được fit lại; không đụng kho cũ.',panel);
}
function automaticUpdatePanel(parent){const panel=e('section',null,parent,'panel pad-panel'),u=state.automatic_update;e('h2','Cập nhật dữ liệu tự động — 5 giải',panel);e('p',u?.status==='WAIT_AUTHORIZATION'?'Chờ đủ quyền vận hành · Chưa tải dữ liệu mạng · Không có công tắc bật/tắt.':'Chưa xác minh trạng thái cập nhật; không tải dữ liệu mạng.',panel);if(u?.status==='WAIT_AUTHORIZATION')e('p','Kế hoạch thử nghiệm: mỗi '+u.interval_candidate_seconds/60+' phút sau khi có phê duyệt và tích hợp nguồn chính thức. Chưa có lượt tải kế tiếp.',panel);return panel;}
function previewPanel(parent){const panel=automaticUpdatePanel(parent);e('p','Kho xem trước riêng, không phải dự báo vận hành.',panel);if(state.updated_at_untrusted)e('p','Quan sát máy (chưa xác minh): '+state.updated_at_untrusted,panel);Object.entries(state.errors||{}).forEach(([k,v])=>e('p',(leagues[k]||k)+': '+v,panel));table(panel,['Giải','Revision','Số trận có dự báo','Chờ giờ'],(state.sources||[]).map(x=>[leagues[x.league],x.revision.slice(0,12),x.rows,x.pending]));}
function archivePanel(parent,detail=false){
 const panel=e('section',null,parent,'panel pad-panel');e('h2','Lưu trữ dự báo xem trước',panel);
 if(!state.archive_enabled){e('p','Kho chưa bật. Khởi chạy với --archive-preview <thư mục cục bộ>.',panel);return;}
 e('p','SQLite cục bộ · Chỉ thêm bản ghi · Không lưu JSON gốc hay tỷ số · Không phải dự báo chính thức.',panel);
 if(state.archive_error)e('p','Lỗi lưu: '+state.archive_error+' — lượt này chưa được xác nhận lưu.',panel);
 if(state.archive_last)e('p','Lượt lưu gần nhất: '+state.archive_last.added+' bản mới; '+state.archive_last.duplicates+' bản trùng bỏ qua; tổng '+state.archive_last.checkpoint[0]+' bản ghi.',panel);
 if(!detail){const open=e('button','Xem lịch sử đã lưu',panel,'secondary-btn');open.onclick=()=>{route='he-thong';render();loadArchive();};return;}
 const read=e('button','Đọc lịch sử đã lưu',panel,'secondary-btn'),backup=e('button','Tạo bản sao lưu',panel,'secondary-btn');read.disabled=backup.disabled=archiveBusy;read.onclick=()=>loadArchive();backup.onclick=async()=>{archiveBusy=true;render();try{const d=await request('/api/preview-backup',{method:'POST',headers:{'Content-Type':'application/json','X-Bacazo-Token':state.csrf},body:'{}'});archiveMessage='Sao lưu: '+d.file+' | Biên nhận: '+d.receipt+' | SHA-256: '+d.sha256+' | checkpoint: '+d.checkpoint.join(' / ');}catch(err){archiveMessage='Lỗi sao lưu: '+err.message;}finally{archiveBusy=false;render();}};
 if(archiveMessage)e('p',archiveMessage,panel);
 if(!archiveView){e('p','Đọc lịch sử để xem dữ liệu từ ổ đĩa, không cần kết nối nguồn.',panel);return;}
 e('p','Tổng '+archiveView.count+' bản ghi của '+archiveView.fixtures+' trận (tại lần đọc gần nhất). Đang xem '+archiveView.records.length+' bản.',panel);
 const older=e('button','Xem trang cũ hơn',panel,'secondary-btn');older.disabled=archiveBusy||!archiveView.next_before;older.onclick=()=>loadArchive(archiveView.next_before);e('p','Checkpoint nội bộ: '+archiveView.checkpoint.join(' / '),panel);
 const rows=[...archiveView.records].reverse();table(panel,['STT','Giải','Ngày','Giờ VN','Trận','1 / X / 2','Thời điểm ghi (UTC máy)','Phiên bản','Nguồn'],rows.map(x=>{const f={...x,...x.kickoff_meta};return [x.seq,leagues[x.league],fixtureDay(f),fixtureClock(f),x.home+' – '+x.away,fmt(x.p_nano),x.recorded_at_untrusted,x.first?'Bản đầu tiên':'Bản thay đổi',x.source.revision.slice(0,12)];}),'Chưa có dự báo xem trước đã lưu.');
}
async function loadArchive(before=null){if(archiveBusy)return;archiveBusy=true;archiveMessage='';render();try{archiveView=await request('/api/preview-archive'+(before?'?before='+encodeURIComponent(before):''));}catch(err){archiveView=null;archiveMessage='Không đọc được kho: '+err.message;}finally{archiveBusy=false;render();}}
function predictionFilter(parent,compact=false){
 const range=dateRange(dateFilter,ictDay()),shell=e('section',null,parent,'filter-shell prediction-filter'),group=e('div',null,shell,'filter-group date-group');
 e('span','Chọn ngày',group,'filter-label');const controls=e('div',null,group,'filter-controls');
 const update=(mode,day,focusId)=>{dateFilter.mode=mode;dateFilter.day=day;render();$(focusId)?.focus({preventScroll:true});};
 for(const [mode,label] of [['today','Hôm nay'],['tomorrow','Ngày mai'],['week','7 ngày tới']]){
  const b=e('button',label,controls,'filter-chip'+(dateFilter.mode===mode?' active':''));b.type='button';b.id='date-filter-'+mode;b.setAttribute('aria-pressed',String(dateFilter.mode===mode));b.onclick=()=>update(mode,'',b.id);
 }
 const picker=e('input',null,controls,'date-picker');picker.type='date';picker.id='prediction-date';picker.value=range[0];picker.setAttribute('aria-label','Chọn ngày cụ thể');picker.onchange=()=>{if(picker.value&&picker.validity.valid)update('custom',picker.value,picker.id);};
 e('span','Múi giờ Việt Nam (UTC+7)',compact?group:shell,'tz-note');
 if(!state?.owner_live_view)e('p',''+(range[0]===range[1]?displayDay(range[0]):displayDay(range[0])+' – '+displayDay(range[1]))+' · Trận thiếu múi giờ: lọc theo ngày nguồn, chưa xác minh ngày/giờ Việt Nam.',parent,'prediction-date-note');
 return range;
}
function predictionTable(parent,fs,ps,by,preview){
 const range=predictionFilter(parent),selected=ps.filter(p=>matchesDate(by.get(p.fixture_id),range));
 selected.sort((a,b)=>{const x=by.get(a.fixture_id),y=by.get(b.fixture_id);return fixtureDay(x).localeCompare(fixtureDay(y))||fixtureClock(x).localeCompare(fixtureClock(y));});
 const panel=e('section',null,parent,'panel pad-panel');e('h2',(range[0]===range[1]?'Tất cả trận trong ngày':'Tất cả trận trong 7 ngày')+' ('+selected.length+' trận có dự báo)',panel);
 const empty=preview&&!state.online?'Chưa có dữ liệu xem trước; cập nhật tự động chờ quyền.':preview&&state.busy?'Đang cập nhật dữ liệu…':!fs.length?'Kho lịch thử nghiệm chưa có dữ liệu.':!ps.length?'Đã có lịch nhưng chưa có dự báo được khóa.':'Không có dự báo trong khoảng ngày đã chọn.';
 if(!preview&&!fs.length){e('p','Bản TEST_ONLY không tự nhập dữ liệu lịch sử hoặc tải nguồn. Để thử luồng dự báo, vào Lịch thi đấu và nhập fixtures/TEST_en_with_time.json (en, 2026-27, ngày tham chiếu 14/11/2026; trận mẫu ngày 15/11/2026, 19:00 ICT).',panel);const open=e('button','Mở màn hình nhập lịch thử nghiệm',panel,'secondary-btn');open.type='button';open.onclick=()=>{invalidateOutcome();route='lich-thi-dau';render();};}
 else if(!preview&&!selected.length&&ps.length)e('p','Kho có '+ps.length+' dự báo thử nghiệm đã khóa. Hãy chọn ngày có lịch đã nhập.',panel);
 table(panel,['Giải', 'Ngày (ICT nếu có offset)', 'Giờ Việt Nam', 'Trận','1 / X / 2','Ghi chú'],selected.map(p=>{const f=by.get(p.fixture_id);return [leagues[f.league],fixtureDay(f),fixtureClock(f),f.home+' – '+f.away,fmt(p.p_nano),preview?(timeLabel(f)+(p.unknown_teams.length?' · Tham số trung tính: '+p.unknown_teams.join(', '):' · Xem trước')):'Đã khóa thử; '+(p.unknown_teams.length?'đội giả / fallback':'')];}),empty);
 if(preview)pendingPanel(parent,range);
}
function pendingPanel(parent,range=null){const pending=(state.pending||[]).filter(f=>!range||matchesDate(f,range));if(!pending.length)return;const panel=e('section',null,parent,'panel pad-panel');e('h2','Trận chờ xác minh giờ',panel);e('p','Không đủ thông tin giờ hoặc có mâu thuẫn giữa các nguồn.',panel);table(panel,['Giải','Ngày nguồn','Giờ nguồn (chưa xác minh)','Trận','Trạng thái'],pending.map(f=>[leagues[f.league],f.date,f.source_time_raw||'Chưa có',f.home+' – '+f.away,timeLabel(f)]));}
function schedulePanel(parent){
 if(!state.schedule_enabled)return;
 const panel=e('section',null,parent,'panel pad-panel');e('h2','Lịch sử thay đổi giờ thi đấu',panel);
 e('p','UTC lưu trữ · Giờ Việt Nam hiển thị · Không sửa bản cũ. '+(state.kickoff_file_enabled?'Đã cấu hình nguồn giờ bổ sung.':'Chưa cấu hình nguồn giờ bổ sung.'),panel);
 if(state.schedule_error)e('p','Lỗi lưu lịch: '+state.schedule_error,panel);
 if(state.schedule_added!=null)e('p','Phiên bản lịch mới lượt gần nhất: '+state.schedule_added,panel);
 const btn=e('button','Đọc lịch sử giờ thi đấu',panel,'secondary-btn');btn.onclick=async()=>{btn.disabled=true;try{scheduleView=await request('/api/schedule-history');scheduleMessage='';}catch(err){scheduleMessage=err.message;}render();};
 if(scheduleMessage)e('p',scheduleMessage,panel);
 if(scheduleView){e('p','Tổng '+scheduleView.count+' phiên bản; xem tối đa 200 bản gần nhất.',panel);table(panel,['Giải','Trận','Ngày nguồn','Giờ VN','UTC','Trạng thái','Ghi nhận UTC'],scheduleView.records.map(x=>[leagues[x.league],x.home+' – '+x.away,x.date,fixtureDay(x)+' '+fixtureClock(x),x.kickoff_utc||'—',timeLabel(x)+' · '+x.schedule_status,x.recorded_at_utc]));}
}
// OWNER_HISTORY_START
let ownerLeague='all',ownerQuery='',ownerFixture=null,ownerResultSeason='all',ownerSort={key:'home',dir:'desc'},ownerLimit='all';
function ownerChronological(a,b){return fixtureDay(a).localeCompare(fixtureDay(b))||(a.calendar_time_ict||'99:99').localeCompare(b.calendar_time_ict||'99:99')||a.league.localeCompare(b.league)||a.home.localeCompare(b.home)||a.away.localeCompare(b.away)||a.candidate_key.localeCompare(b.candidate_key);}
function ownerSortRows(rows,sort,lookup){
 const keys={home:'home_win',draw:'draw',away:'away_win'},key=keys[sort.key],sign=sort.dir==='desc'?-1:1;
 return [...rows].sort((a,b)=>{
  if(!key)return sign*ownerChronological(a,b);
  const x=lookup(a)?.probabilities_1x2?.[key],y=lookup(b)?.probabilities_1x2?.[key];
  if(x==null||y==null)return x==null&&y==null?ownerChronological(a,b):x==null?1:-1;
  return sign*(x-y)||ownerChronological(a,b);
 });
}
function ownerTeamForm(history,fixture,team,today){
 const cutoff=fixture.date<today?fixture.date:today;
 const eligible=history.filter(o=>o.league===fixture.league&&o.state==='SCORE_SOURCE_UNVERIFIED'&&o.official90===false&&Array.isArray(o.source_score)&&o.source_score.length===2&&o.source_score.every(n=>Number.isInteger(n)&&n>=0)&&o.date<cutoff&&(o.home===team||o.away===team));
 const days=new Map();for(const x of eligible)days.set(x.date,(days.get(x.date)||0)+1);
 return eligible.filter(x=>days.get(x.date)===1).sort((a,b)=>b.date.localeCompare(a.date)).slice(0,5).map(o=>{const home=o.home===team,[a,b]=o.source_score,gf=home?a:b,ga=home?b:a;return {date:o.date,season:o.season,opponent:home?o.away:o.home,venue:home?'Nhà':'Khách',gf,ga,result:gf>ga?'T':gf===ga?'H':'B',source_kind:o.source_kind};});
}
function ownerPrediction(f,index=null){
 const p=index?index.get(f.candidate_key):(state.model_predictions||[]).find(v=>v.fixture_id===f.candidate_key);
 const q=p?.probabilities_1x2,eg=p?.expected_goals,top=p?.top_scores;
 const probs=q?[q.home_win,q.draw,q.away_win]:[];
 return p&&p.status==='PREVIEW_ONLY'&&probs.length===3&&probs.every(n=>Number.isFinite(n)&&n>=0&&n<=1)&&Math.abs(probs.reduce((a,b)=>a+b,0)-1)<1e-7&&eg&&Number.isFinite(eg.home)&&eg.home>0&&Number.isFinite(eg.away)&&eg.away>0&&Array.isArray(top)&&top.length===3&&top.every(x=>Number.isInteger(x.home_goals)&&x.home_goals>=0&&Number.isInteger(x.away_goals)&&x.away_goals>=0&&Number.isFinite(x.probability)&&x.probability>=0&&x.probability<=1)?p:null;
}
function ownerScorelineItems(prediction){
 if(!prediction||!Array.isArray(prediction.top_scores)||prediction.top_scores.length!==3)return [];
 return prediction.top_scores.map((item,index)=>({rank:'KB '+(index+1),score:item.home_goals+' – '+item.away_goals,probability:item.probability}));
}
function ownerPredictionReason(f){
 const reason=state.model_errors?.[f.candidate_key],code=ownerModelCode(f.league),coverage=state.model_league_coverage?.[code];
 if(reason==='INSUFFICIENT_LEAGUE_HISTORY')return 'Không đủ số trận lịch sử trước ngày fixture theo điều kiện của mô hình.';
 if(reason==='INVALID_LEAGUE_BASELINE'||reason==='INVALID_EXPECTED_GOALS'||reason==='INVALID_SCORE_MATRIX')return 'Dữ liệu đầu vào không tạo được ma trận xác suất hợp lệ; hệ thống không tạo dự báo thay thế.';
 if(reason==='INVALID_TEAM'||reason==='INVALID_FIXTURE')return 'Tên đội hoặc thông tin trận đấu không hợp lệ.';
 if(reason)return 'Không có dự báo: '+reason+'.';
 if(state.model_status==='HISTORY_UNAVAILABLE')return 'Không nạp được hai gói lịch sử đã pin; mô hình đang tạm dừng.';
 if(coverage?.status==='NO_CURRENT_SOURCE')return 'Chưa tìm được nguồn lịch mùa 2026–27 đủ điều kiện cho giải này.';
 if(coverage?.status==='FEED_CONFIGURED_NOT_ACTIVE')return 'Đã có route lịch, nhưng đang chờ xác nhận quyền sử dụng hoặc điều kiện kích hoạt nguồn.';
 if(coverage?.status==='WAIT_CAPTURE_AUTHORIZATION')return 'Route đã cấu hình; capture đang chờ hồ sơ V3 được Owner phê duyệt.';
 if(state.source_kind!=='LIVE_CAPTURE')return 'Chờ nguồn lịch live hợp lệ; không dùng lịch sử để dựng fixture hiện tại.';
 if(f.date<ictDay())return 'Trận đã qua ngày thi đấu; mô hình chỉ tính fixture sắp diễn ra.';
 if(state.model_status==='WAIT_LIVE_SOURCE')return 'Chờ nguồn lịch live hợp lệ.';
 return 'Trận chưa đủ điều kiện dự báo (có thể đã có tỷ số, không còn upcoming hoặc thông tin fixture chưa hợp lệ).';
}
function ownerHistoryDetail(parent,f,today){
 const panel=e('section',null,parent,'panel pad-panel owner-detail');e('h2','Chi tiết trận đấu',panel);
 if(!f){e('p','Chọn một trận để xem chi tiết và phong độ.',panel);return;}
 e('p',ownerLeagueLabel(f.league)+' · '+fixtureDay(f)+' · '+(f.calendar_date_ict?'Giờ Việt Nam: ':'Ngày nguồn · ')+fixtureClock(f),panel,'owner-detail-meta');
 const teams=e('div',null,panel,'owner-team-pair');e('strong',f.home,teams);e('span','VS',teams,'owner-vs');e('strong',f.away,teams);
 e('p','Giờ nguồn: '+(f.source_time_raw||'Chưa có')+' · '+timeLabel(f),panel,'owner-time-note');
 const prediction=ownerPrediction(f);
 e('h3','Dự báo thống nhất · BACAZO SCORELINE-01',panel,'owner-section-label');
 const probs=e('div',null,panel,'owner-probs');
 for(const [key,label] of [['home_win','Chủ nhà thắng'],['draw','Hòa'],['away_win','Khách thắng']]){
  const value=prediction?.probabilities_1x2?.[key],maximum=prediction?Math.max(prediction.probabilities_1x2.home_win,prediction.probabilities_1x2.draw,prediction.probabilities_1x2.away_win):null;
  const b=e('div',null,probs,'large-prob'+(prediction&&value===maximum?' owner-max':''));e('span',label,b);e('strong',Number.isFinite(value)?(value*100).toFixed(2)+'%':'—',b);
 }
 if(prediction){
  const expected=e('div',null,panel,'owner-scoreline-expected');
  e('span','Bàn thắng kỳ vọng chủ nhà: '+prediction.expected_goals.home.toFixed(2),expected);
  e('span','Bàn thắng kỳ vọng khách: '+prediction.expected_goals.away.toFixed(2),expected);
  const scoreGrid=e('div',null,panel,'owner-scoreline-grid');
  prediction.top_scores.forEach((item,i)=>{const card=e('div',null,scoreGrid,'owner-scoreline-card'+(i===0?' owner-scoreline-top':''));e('strong',item.home_goals+' – '+item.away_goals,card);e('span',(item.probability*100).toFixed(2)+'%',card);e('small','Top '+(i+1),card);});
  const warnings=prediction.data_quality?.warnings||[];
  if(warnings.length)e('p',warnings.map(x=>x.message).join(' '),panel,'muted');
  e('p',prediction.model.model_id+' · phiên bản '+prediction.model.model_version+' · half-life '+prediction.model.half_life_days+' ngày · smoothing '+prediction.model.smoothing_matches+' trận.',panel,'muted');
 }else e('p',ownerPredictionReason(f),panel,'muted');
 e('p','Một mô hình Poisson độc lập tạo đồng thời xác suất 1X2 và Top 3 tỷ số. Đây là dự báo xem trước, chưa khóa chính thức.',panel,'muted');
 const reason=e('div',null,panel,'reason-box');e('div','Diễn giải dữ liệu lịch sử',reason,'reason-title');e('div','Mô hình dùng các trận cùng giải có ngày nhỏ hơn ngày fixture; không dùng kết quả cùng ngày hoặc tương lai. Tên đội được đối sánh chính xác sau chuẩn hóa Unicode và khoảng trắng.',reason,'reason-content');
 const form=e('section',null,panel,'owner-form');e('h2','Phong độ 5 trận gần nhất',form);
 for(const team of [f.home,f.away]){const rows=ownerTeamForm(state.team_history||[],f,team,today);e('h3',team,form);const marks=e('div',null,form,'owner-form-marks');for(let i=0;i<5;i++){const r=rows[i];const tile=e('span',r?r.result:'—',marks,'owner-form-mark '+(r?'result-'+r.result:'result-empty'));if(r)tile.title=r.date+' · '+r.opponent+' · '+r.gf+'–'+r.ga+' · '+r.venue;}
  const count=k=>rows.filter(v=>v.result===k).length;e('p',rows.length+'/5 trận có dữ liệu · '+count('T')+' thắng, '+count('H')+' hòa, '+count('B')+' thua',form);
  const history=e('details',null,form,'owner-history-details');e('summary','Xem lịch sử '+team,history);table(history,['Ngày nguồn','Đối thủ','Sân','Tỷ số đội'],rows.map(r=>[r.date,r.opponent,r.venue,r.gf+' – '+r.ga]),'Chưa có trận lịch sử đủ điều kiện.');}
 e('p','T = thắng · H = hòa · B = bại. Hiển thị từ mới đến cũ. Tỷ số nguồn chưa được xác minh Official90.',form,'muted');
}
const homeExtraLeagues={
 'gr.1':'Super League Hy Lạp','dk.1':'Superliga Đan Mạch','se.1':'Allsvenskan','no.1':'Eliteserien',
 'ro.1':'Liga I Romania','ru.1':'Premier League Nga','pl.1':'Ekstraklasa','pl.2':'I Liga Ba Lan',
 'wal.1':'Cymru Premier','hr.1':'HNL Croatia','cz.1':'First League Séc','ua.1':'Premier League Ukraine',
 'cy.1':'First Division Síp','sk.1':'Super Liga Slovakia','si.1':'PrvaLiga Slovenia','nl.2':'Eerste Divisie'
};
const openfootballExpansionCodes=['en.5','de.3','br.1','br.2','ar.1','mx.1','mx.2','mls','jp.1','au.1','cn.1','kz.1','uefa.cl','uefa.el','uefa.conf'];
function ownerLeagueChoices(currentRoute,coverage={}){
 const core=Object.entries(modelLeagues);
 if(currentRoute!=='tong-quan')return core;
 const added=openfootballExpansionCodes.filter(code=>coverage[code]?.live_fixture_feed&&coverage[code]?.predicted_fixtures>0);
 return [...core.filter(([code])=>code!=='at.2'),...Object.entries(homeExtraLeagues),...added.map(code=>[code,coverage[code].name||code])];
}
function ownerMatchScreen(target,range,toolbar=null,matchFilters=toolbar){
 const filters=toolbar||e('section',null,target,'filter-shell owner-extra-filters');
 const controls=matchFilters||filters;
 const leagueChoices=ownerLeagueChoices(route,state.model_league_coverage);
 if(ownerLeague!=='all'&&!leagueChoices.some(([code])=>code===ownerLeague))ownerLeague='all';
 const lg=e('div',null,filters,'owner-league-group');e('span','Giải đấu',lg,'filter-label');const chips=e('div',null,lg,'filter-controls');const leagueButtons=[];
 const search=e('label',null,controls,'owner-search-group');e('span','Tìm đội bóng',search,'filter-label');const q=e('input',null,search,'date-picker');q.type='search';q.placeholder='Nhập tên đội bóng';q.setAttribute('aria-label','Tìm đội');q.value=ownerQuery;
 const limitGroup=e('label',null,controls,'owner-limit-group');e('span','Số trận hiển thị',limitGroup,'filter-label');const limit=e('select',null,limitGroup,'date-picker');limit.setAttribute('aria-label','Số trận hiển thị');for(const [k,v] of [['all','Tất cả'],['5','5 trận'],['10','10 trận']]){const o=e('option',v,limit);o.value=k;}limit.value=ownerLimit;
 const grid=e('div',null,target,'dashboard-layout owner-match-layout');const left=e('section',null,grid,'panel pad-panel owner-match-list'),right=e('div',null,grid,'owner-match-detail');
 const renderSelection=fixture=>{right.replaceChildren();ownerHistoryDetail(right,fixture,ictDay());};
 const update=(focusKey=null)=>{left.replaceChildren();
  const term=ownerQuery.trim().toLocaleLowerCase(),index=new Map();for(const p of state.model_predictions||[])if(!index.has(p.fixture_id))index.set(p.fixture_id,p);const lookup=f=>ownerPrediction(f,index);
  const base=state.fixtures.filter(f=>(!range||matchesDate(f,range))&&(ownerLeague==='all'||ownerModelCode(f.league)===ownerLeague)&&(!term||(f.home+' '+f.away).toLocaleLowerCase().includes(term)));
  const sorted=ownerSortRows(base,ownerSort,lookup),rows=ownerLimit==='all'?sorted:sorted.slice(0,Number(ownerLimit));
  const selected=rows.find(f=>f.candidate_key===ownerFixture)||rows[0];ownerFixture=selected?.candidate_key||null;
  e('h2','Danh sách trận đấu ('+rows.length+(rows.length!==base.length?' / '+base.length:'')+')',left);
  e('p','Chọn tiêu đề Ngày / giờ VN, Chủ nhà, Hòa hoặc Khách để sắp xếp tăng/giảm. Xác suất xem trước, chưa khóa chính thức.',left,'owner-sort-note');
  const wrap=e('div',null,left,'clean-table owner-fixture-scroll'),t=e('table',null,wrap,'simple-table owner-fixtures'),head=e('tr',null,e('thead',null,t));
  let focus=null;
  for(const [label,key] of [['Giải',null],['Ngày / giờ VN','date'],['Trận',null],['Chủ nhà','home'],['Hòa','draw'],['Khách','away'],['Dự báo tỷ số',null]]){
   const th=e('th',key?null:label,head);th.scope='col';if(!key)continue;
   const active=ownerSort.key===key;th.setAttribute('aria-sort',active?(ownerSort.dir==='asc'?'ascending':'descending'):'none');
   const b=e('button',label+' '+(active?(ownerSort.dir==='asc'?'↑':'↓'):'↕'),th,'owner-sort-button'+(active?' owner-sort-active':''));b.type='button';b.setAttribute('aria-label','Sắp xếp '+label);b.title=active?'Đảo chiều sắp xếp':key==='date'?'Từ sớm đến muộn':'Từ cao xuống thấp';if(focusKey===key)focus=b;
   b.onclick=()=>{ownerSort={key,dir:active?(ownerSort.dir==='asc'?'desc':'asc'):key==='date'?'asc':'desc'};update(key);};
  }
  const body=e('tbody',null,t);
  let activeRow,activeButton;
  for(const f of rows){
   const tr=e('tr',null,body,selected===f?'owner-selected':'');const prediction=lookup(f);
   e('td',ownerLeagueLabel(f.league),tr);const clockCell=e('td',fixtureDay(f)+' · '+fixtureClock(f).replace(' (tham khảo)','')+(f.calendar_kind&&!f.calendar_date_ict?' (ngày nguồn)':''),tr);clockCell.title=timeLabel(f);
   const cell=e('td',null,tr);const b=e('button',f.home+' – '+f.away,cell,'owner-fixture-button');b.type='button';b.setAttribute('aria-pressed',String(selected===f));
   if(selected===f){activeRow=tr;activeButton=b;}
   b.onclick=()=>{
    if(activeButton===b)return;
    activeRow.classList.remove('owner-selected');
    activeButton.setAttribute('aria-pressed','false');
    activeRow=tr;activeButton=b;ownerFixture=f.candidate_key;
    tr.classList.add('owner-selected');
    b.setAttribute('aria-pressed','true');
    renderSelection(f);
   };
   for(const key of ['home_win','draw','away_win']){const td=e('td',null,tr,'owner-prob-cell'),value=prediction?.probabilities_1x2?.[key];const maximum=prediction?Math.max(prediction.probabilities_1x2.home_win,prediction.probabilities_1x2.draw,prediction.probabilities_1x2.away_win):null;e('span',Number.isFinite(value)?(value*100).toFixed(2)+'%':'—',td,'owner-prob-chip'+(prediction&&value===maximum?' owner-max':''));}
   const scoreCell=e('td',null,tr,'owner-scoreline-cell');
   const scoreSummary=e('div',null,scoreCell,'owner-scoreline-inline');
   const scoreItems=ownerScorelineItems(prediction);
   if(scoreItems.length){e('span','R41',scoreSummary,'owner-scoreline-inline-label');for(const item of scoreItems){const chip=e('span',null,scoreSummary,'owner-scoreline-inline-chip'+(item.rank==='KB 1'?' owner-scoreline-inline-top':''));e('small',item.rank,chip);e('strong',item.score,chip);if(Number.isFinite(item.probability))chip.title='Xác suất '+(item.probability*100).toFixed(2)+'%';chip.setAttribute('aria-label',item.rank+' tỷ số '+item.score+(Number.isFinite(item.probability)?', xác suất '+(item.probability*100).toFixed(2)+'%':''));}}
   else e('span','Chưa có dự báo',scoreSummary,'owner-scoreline-inline-empty');
  }
  if(body.rows.length>15){
   const tail=body.rows[14].getBoundingClientRect().bottom;
   wrap.style.maxHeight=Math.ceil(tail-wrap.getBoundingClientRect().top+2)+'px';
  }else wrap.style.maxHeight='none';
  if(!rows.length)e('p','Không có trận trong bộ lọc này.',left);renderSelection(selected);if(focus)focus.focus();
 };
 for(const [k,v] of [['all',leagueChoices.length+' giải'],...leagueChoices]){const b=e('button',v,chips,'filter-chip');b.type='button';leagueButtons.push([k,b]);b.onclick=()=>{ownerLeague=k;paintLeague();update();};}
 function paintLeague(){for(const [k,b] of leagueButtons){b.className='filter-chip'+(k===ownerLeague?' active':'');b.setAttribute('aria-pressed',String(k===ownerLeague));}}
 limit.onchange=()=>{ownerLimit=limit.value;update();};q.oninput=()=>{ownerQuery=q.value;update();};paintLeague();update();
}
// OWNER_HISTORY_END
function ownerBottomInfo(target,range,panel,hs){
 const info=e('section',null,target,'panel pad-panel owner-bottom-info');
 e('h2','Thông tin dữ liệu nguồn',info);
 const summary=e('div',null,info,'owner-bottom-grid');
 const cardA=e('div',null,summary,'owner-info-card');
 e('h3','Trạng thái nguồn',cardA);
 e('p','Nguồn riêng · Chưa xác minh, chưa admission.',cardA);
 const dateText=range[0]===range[1]?displayDay(range[0]):displayDay(range[0])+' – '+displayDay(range[1]);
 e('p',dateText+' · Ngày VN theo offset/chứng cứ hoặc giờ tham khảo; nếu thiếu, mâu thuẫn hay lịch chưa hiệu lực thì dùng ngày nguồn.',cardA);
 const cardB=e('div',null,summary,'owner-info-card');
 e('h3','Cập nhật tự động',cardB);
 const u=state.automatic_update;
  const revision=state.revision,revisionLabel=state.schedule_provider==='sportstatsapi'?'SportStatsAPI '+(typeof revision==='string'?revision.slice(0,12):'—'):typeof revision==='string'?revision:revision?('OpenFootball '+(revision.openfootball||'—')+' · OpenMatchday '+(revision.open_matchday||'—')):null;
  e('p',u.status==='FAILED_NO_PARTIAL_PUBLISH'?'Nguồn lỗi, thử lại sau 15 phút.':u.status==='WORKER_FAILED_RESTART_REQUIRED'?'Worker lỗi, cần khởi động lại app.':revisionLabel?'Revision '+revisionLabel:'Đang chờ lượt tải từ mạng.',cardB);
  if(u.last_error_code)e('p','Mã lỗi kỹ thuật: '+u.last_error_code,cardB,'muted');
  if(u.last_error_stage)e('p','Bước nhận nguồn bị lỗi: '+u.last_error_stage+' (chưa đủ căn cứ kết luận nguyên nhân HTTP 403).',cardB,'muted');
 if(state.received_local_utc)e('p','Giờ nhận (VN): '+ictStamp(state.received_local_utc)+' (không phải thời điểm tin cậy H24).',cardB);
 const scorelineCard=e('div',null,info,'owner-info-card owner-scoreline-coverage');e('h3','BACAZO SCORELINE-01 · Phạm vi lịch sử 20 giải',scorelineCard);
 const quality=state.model_history_quality,coverage=state.model_league_coverage||{};
 if(quality){e('p',quality.valid_match_count.toLocaleString('vi-VN')+' trận score.ft hợp lệ · '+quality.rejected_rows+' bản ghi bị loại theo quy tắc đầu vào của gói công thức · '+quality.league_count+' giải.',scorelineCard);e('p','Nguồn lịch sử được pin SHA-256 theo hai ZIP gốc; dữ liệu lịch sử không đồng nghĩa lịch thi đấu live.',scorelineCard);}else e('p','Không nạp được dữ liệu lịch sử đã pin.',scorelineCard);
 const coverageRows=Object.entries(coverage).sort((a,b)=>a[0].localeCompare(b[0])).map(([code,item])=>{const feed=item.live_fixture_feed?'Route bật':item.feed_configured?'Đã cấu hình / chờ':'Chưa có nguồn';const status=item.status==='READY'?'Đã dự báo':item.status==='NO_UPCOMING_FIXTURES'?'Chưa có trận upcoming':item.status==='PARTIAL_OR_ERROR'?'Thiếu dự báo/lỗi':item.status==='WAIT_LIVE_SOURCE'?'Chờ batch lịch':item.status==='WAIT_CAPTURE_AUTHORIZATION'?'Chờ V3 authorization':item.status==='FEED_CONFIGURED_NOT_ACTIVE'?'Chờ quyền / độ mới':item.status==='NO_CURRENT_SOURCE'?'Thiếu nguồn mùa mới':item.status==='HISTORY_UNAVAILABLE'?'Thiếu lịch sử':'Chưa xác định';return [item.name,item.history_matches||0,item.last_result_date||'—',feed,item.upcoming_fixtures||0,item.predicted_fixtures||0,status];});
 table(scorelineCard,['Giải','Trận lịch sử','KQ cuối','Lịch live','Upcoming','Đã dự báo','Trạng thái'],coverageRows,'Chưa có thông tin phạm vi giải.');
 e('p','Route đang bật: '+(state.model_live_feed_count||0)+'/20 · Có nguồn được cấu hình: '+(state.model_live_feed_configured_count||0)+'/20 · Chưa có nguồn: '+(state.model_live_feed_missing_count||0)+' · '+(state.model_status||'WAIT_LIVE_SOURCE'),scorelineCard);
 e('p',state.schedule_provider==='sportstatsapi'?'Nguồn lịch chính: SportStatsAPI · OpenFootball/OpenMatchday chỉ đối chiếu, không fallback tự động.':'OpenMatchday: '+(state.model_open_matchday_enabled?'đã bật cấu hình':'đang HOLD — quyền phi thương mại / độ mới chưa đạt')+' · Capture network: '+(state.model_live_feed_network_authorized?'được V3 cho phép':'đang HOLD'),scorelineCard);
 info.appendChild(panel);
 if(hs.length||state.history_error){const hist=e('div',null,info,'owner-info-card owner-history-note');e('h3','Lịch sử dùng cho phong độ',hist);if(hs.length)e('p',hs.map(x=>x.season+' · '+x.scores+' tỷ số nguồn'+(x.source_kind==='LIVE_CAPTURE'?' (live)':' (bản ZIP)')).join(' | '),hist);if(state.history_error)e('p','Chưa đọc được mùa lịch sử cục bộ.',hist);} 
}

function ownerLivePanel(target){
 const u=state.automatic_update,banner=document.querySelector('.demo-banner');banner.replaceChildren();banner.classList.add('is-collapsed');$('header-date').textContent='PC · AUTO ONLINE';
 const panel=e('section',null,null,'owner-source-panel');e('h3','Nguồn lịch: '+(state.model_live_feed_count||0)+'/20 route bật · '+(state.model_live_feed_configured_count||0)+'/20 có cấu hình — mùa '+state.season,panel);
 const archive=state.source_kind==='OWNER_ARCHIVE_SNAPSHOT';
  const sourceRows=state.sources||[],sportStatsCount=sourceRows.filter(x=>x.provider==='sportstatsapi').length,openFootballCount=sourceRows.filter(x=>x.provider==='openfootball').length,openMatchdayCount=sourceRows.filter(x=>x.provider==='open-matchday').length;
  const build=state.source_build_summary;if(build)e('p','OpenMatchday build (VN): '+ictStamp(build.generated_utc)+' · tuổi '+build.age_hours+' giờ / ngưỡng '+build.max_age_hours+' giờ.',panel);
  e('p',archive?'Đang xem bản JSON nguồn cục bộ do Owner cung cấp. Chưa phải lượt tải mới.':state.source_kind==='LIVE_CAPTURE'&&state.schedule_provider==='sportstatsapi'?'Đã nhận '+sportStatsCount+' nguồn lịch SportStatsAPI theo batch. OpenFootball/OpenMatchday chỉ là nguồn đối chiếu, không tự động fallback.':state.source_kind==='LIVE_CAPTURE'?'Đã nhận '+sourceRows.length+' nguồn lịch theo batch: OpenFootball '+openFootballCount+' · OpenMatchday '+openMatchdayCount+'.':'Chưa có batch hợp lệ; network capture vẫn chịu authorization gate.',panel);
 const configured=(Array.isArray(u?.configured_leagues)?u.configured_leagues.length:(state.model_live_feed_configured_count||0));
 const liveCount=state.source_kind==='LIVE_CAPTURE'?sourceRows.length:0;
 e('p','Độ phủ lịch thực nhận: '+liveCount+'/'+configured+' giải nguồn đã cấu hình'+(archive?' · bản ZIP dự phòng: '+sourceRows.length+' giải (không phải live)':'')+'. Không quy đổi số giải thành số trận; trận phải lấy từ batch nguồn.',panel);
 if(u?.last_error_code)e('p','Capture lỗi: '+u.last_error_code+(u.last_error_stage?' · bước '+u.last_error_stage:'')+'. Chưa có batch nguồn hợp lệ nên không tính dự báo live.',panel);
 if(state.archive_error)e('p','Không đọc được bản nguồn cục bộ.',panel);
 const cs=state.calendar_summary;if(cs)e('p','Giờ VN: '+(cs.SOURCE_OFFSET+cs.SUPPLEMENTED)+' có offset/chứng cứ · '+cs.LOCAL_ASSUMPTION+' tham khảo · '+(cs.UNKNOWN+cs.CONFLICT+cs.INACTIVE)+' chưa đủ căn cứ hoặc lịch chưa hiệu lực.',panel);if(state.source_attribution){const credit=e('a',state.source_attribution,panel);credit.href=state.source_attribution_url||'https://sportstatsapi.com';credit.target='_blank';credit.rel='noopener noreferrer';}
 if(state.calendar_evidence_error)e('p','Tệp chứng cứ giờ thiếu hợp lệ hoặc quá hạn; không sử dụng. Giờ tham khảo không phải giờ xác nhận.',panel);
 if(state.model_status)e('p','BACAZO SCORELINE-01 · '+(state.model_predictions||[]).length+' trận có dự báo thống nhất'+(state.model_status==='PARTIAL_OR_ERROR'?' · Có fixture chưa tính được':state.model_status==='WAIT_LIVE_SOURCE'?' · Chờ nguồn live':''),panel);
 table(panel,['Giải','Mã nguồn SHA-256','Số lịch'],state.sources.map(x=>[ownerLeagueLabel(x.league),x.sha256,x.rows]),'Chưa có nguồn.');
 if(disconnected){e('p','Mất kết nối backend; không hiển thị dữ liệu.',panel);target.appendChild(panel);return;}
 const hs=state.history_seasons||[];
 if(['tong-quan','du-bao','lich-thi-dau'].includes(route)){
   const homeToolbar=route==='tong-quan'?e('section',null,target,'filter-shell owner-compact-toolbar owner-home-toolbar'):null;
   const range=predictionFilter(target,true);
   const dateToolbar=target.querySelector('.prediction-filter');
   dateToolbar.classList.add('owner-compact-toolbar');
   if(homeToolbar)dateToolbar.classList.add('owner-home-date-strip');
   ownerMatchScreen(target,range,homeToolbar||dateToolbar,dateToolbar);
   ownerBottomInfo(target,range,panel,hs);
 }else if(route==='ket-qua'){
   banner.classList.remove('is-collapsed');e('b','BACAZO V1 — DỮ LIỆU NGUỒN',banner);e('span','Tự động cập nhật · Chưa ghi dự báo chính thức',banner);e('span',disconnected?'AUTO · Mất kết nối PC':u.status==='FAILED_NO_PARTIAL_PUBLISH'?'AUTO · Nguồn lỗi'+(u.last_error_code?' ('+u.last_error_code+')':'')+', thử lại 15 phút':u.status==='WORKER_FAILED_RESTART_REQUIRED'?'AUTO · Cần khởi động lại':u.status==='WAIT_AUTHORIZATION'?'AUTO · Cập nhật chưa hoạt động':state.revision?'AUTO · Đã nhận dữ liệu':'AUTO · Đang tải nguồn',banner,'banner-status');
   const controls=e('section',null,target,'panel pad-panel');e('h2','Lịch sử tỷ số nguồn',controls);const sel=e('select',null,controls,'date-picker');sel.setAttribute('aria-label','Chọn mùa lịch sử');for(const k of ['all',...hs.map(x=>x.season)]){const o=e('option',k==='all'?'Tất cả mùa':k,sel);o.value=k;}sel.value=ownerResultSeason;sel.onchange=()=>{ownerResultSeason=sel.value;render();};
   const rows=(state.team_history||[]).filter(o=>ownerResultSeason==='all'||o.season===ownerResultSeason).sort((a,b)=>b.date.localeCompare(a.date));table(target,['Mùa','Giải','Ngày nguồn','Trận','Tỷ số nguồn (chưa phải Official90)'],rows.map(o=>[o.season,leagues[o.league],o.date,o.home+' – '+o.away,o.source_score.join(' – ')]),'Chưa có tỷ số nguồn.');
 } else if(route==='danh-gia'){
   banner.classList.remove('is-collapsed');e('b','BACAZO V1 — DỮ LIỆU NGUỒN',banner);e('span','Tự động cập nhật · Chưa ghi dự báo chính thức',banner);e('span',state.revision?'AUTO · Đã nhận dữ liệu':'AUTO · Đang tải nguồn',banner,'banner-status');
   const info=e('section',null,target,'panel pad-panel');e('h2','Tổng quan dữ liệu và nguồn',info);e('p','Đã gộp thông tin từ Trang chủ cũ sang đây để Trang chủ ưu tiên danh sách dự báo.',info);target.appendChild(info);target.appendChild(panel);e('p','Chưa có dự báo khóa/Official90 nên chưa có điểm chính thức hoặc báo cáo Telegram. Kho thử nghiệm và lịch sử giữ riêng.',info);
 } else if(route==='he-thong'){
   banner.classList.remove('is-collapsed');e('b','BACAZO V1 — DỮ LIỆU NGUỒN',banner);e('span','Tự động cập nhật · Chưa ghi dự báo chính thức',banner);e('span',state.revision?'AUTO · Đã nhận dữ liệu':'AUTO · Đang tải nguồn',banner,'banner-status');
   target.appendChild(panel);
 } else {target.appendChild(panel);}
}

function captureViewPanel(target){
 if(state.owner_live_view){ownerLivePanel(target);return;}
 const u=state.automatic_update,banner=document.querySelector('.demo-banner');banner.replaceChildren();e('b','BACAZO V1 — dữ liệu nguồn riêng',banner);e('span','Chưa admission · Không dự báo vận hành',banner);$('header-date').textContent='CAPTURE VIEW';
 const panel=e('section',null,target,'panel pad-panel');e('h2','Cập nhật tự động đủ 5 giải',panel);
 e('p','Mùa '+state.season+' · '+(u.status==='WAIT_AUTHORIZATION'?'Quyền Owner V3 đã cấp; thiếu hoặc chưa xác minh chứng cứ máy đích, không kết nối mạng.':u.status==='FAILED_NO_PARTIAL_PUBLISH'?'Lượt tải lỗi; không hiển thị dữ liệu dở hoặc cũ.':u.status==='WORKER_FAILED_RESTART_REQUIRED'?'Tiến trình tải lỗi; cần kiểm tra.':state.revision?'Đã nhận đủ năm giải trong RAM, chưa xác minh và chưa lưu.':'Chưa có lượt tải hoàn chỉnh.'),panel);
 e('p','Không có công tắc online. Không sử dụng kho lịch sử, M0b, chấm điểm hay Telegram ở chế độ này. Giờ nguồn không phải giờ đã xác minh.',panel);
 if(state.received_local_utc)e('p','Nhận đủ batch lúc (VN) '+ictStamp(state.received_local_utc)+' (đồng hồ máy, không phải chứng cứ H24).',panel);
 if(state.official_admission)e('p','Chưa tiếp nhận chính thức: thiếu chứng cứ lưu trữ/thời gian, hợp đồng journal và xác minh kết quả 90 phút.',panel);
 if(disconnected){e('p','Mất kết nối backend; không hiển thị dữ liệu cũ.',panel);return;}
 if(route==='tong-quan'||route==='he-thong')table(panel,['Giải','Revision','Số lịch nguồn'],state.sources.map(x=>[leagues[x.league],x.revision,x.rows]),'Chưa có dữ liệu được thu nhận.');
 else if(route==='lich-thi-dau')table(panel,['Giải','Ngày nguồn','Giờ nguồn (chưa xác minh)','Đội nhà','Đội khách'],state.fixtures.map(f=>[leagues[f.league],f.date,f.source_time_raw||'Chưa có',f.home,f.away]),'Chưa có lịch nguồn.');
 else if(route==='ket-qua')table(panel,['Giải','Ngày nguồn','Trận','Tỷ số nguồn (chưa xác minh 90 phút)','Trạng thái nguồn'],state.capture_observations.map(o=>[leagues[o.league],o.date,o.home+' – '+o.away,o.source_score?.join(' – ')||'Chưa có',o.state]),'Chưa có quan sát kết quả.');
 else e('p','Chế độ chỉ đọc dữ liệu nguồn không tạo dự báo, chỉ số hồi cứu hoặc báo cáo chính thức.',panel);
}
function render(){const target=$('view');target.replaceChildren();target.classList.toggle('owner-compact',!!state?.owner_live_view&&['tong-quan','du-bao','lich-thi-dau'].includes(route));const banner=document.querySelector('.demo-banner');banner.classList.remove('is-collapsed');if(state?.owner_live_view&&route==='du-bao')route='tong-quan';document.querySelectorAll('[data-route]').forEach(b=>{if(b.dataset.route==='du-bao')b.hidden=!!state?.owner_live_view;b.classList.toggle('active',b.dataset.route===route);if(b.dataset.route===route)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});
 const t=e('div',null,target,'page-title');e('h1',names[route],t);if(!state?.owner_live_view)e('p',state?.scope==='LIVE_CAPTURE_VIEW_NOT_ADMITTED'?'Nguồn riêng · Chưa xác minh, chưa admission':state?.scope==='ONLINE_PREVIEW_NOT_ADMITTED'?'Xem trước trực tuyến · M0b nguyên bản · Không phải dự báo vận hành':'Ứng viên ngoại tuyến · M0b giữ nguyên · Dữ liệu giả, không phải dự báo vận hành',t);if(!state){e('p','Chưa kết nối backend cục bộ.',target);return;}
 if(state.scope==='LIVE_CAPTURE_VIEW_NOT_ADMITTED'){captureViewPanel(target);return;}
 if(mutationBusy){e('p','STALE/UNKNOWN — đang chờ xác nhận và đồng bộ kho; không gửi lại.',target,'panel pad-panel');return;}
 if(syncRequired){e('p','STALE/UNKNOWN — chưa xác minh kết quả yêu cầu trước. Không hiển thị điểm cũ hoặc cho gửi lại.',target,'panel pad-panel');const retry=e('button','Đồng bộ trạng thái',target,'secondary-btn');retry.onclick=()=>refresh().catch(err=>notify(err.message));return;}
 if(disconnected&&state.scope==='ONLINE_PREVIEW_NOT_ADMITTED'){e('p','Mất kết nối backend. Dữ liệu chưa được cập nhật; không hiển thị dự báo cũ.',target,'panel pad-panel');return;}
 const fs=[...state.fixtures].sort((a,b)=>a.date.localeCompare(b.date)||a.league.localeCompare(b.league)||a.home.localeCompare(b.home)), by=new Map(fs.map(x=>[x.fixture_id,x])), ps=[...state.forecasts].sort((a,b)=>by.get(a.fixture_id).date.localeCompare(by.get(b.fixture_id).date)||by.get(a.fixture_id).league.localeCompare(by.get(b.fixture_id).league)||by.get(a.fixture_id).home.localeCompare(by.get(b.fixture_id).home));
 if(state.scope==='ONLINE_PREVIEW_NOT_ADMITTED'){
 const banner=document.querySelector('.demo-banner');banner.replaceChildren();e('b','BACAZO V1 — XEM TRƯỚC',banner);e('span',state.archive_enabled?'Lưu lịch sử xem trước · Không chính thức':'Không lưu dự báo chính thức',banner);e('span','Chờ quyền cập nhật tự động',banner,'banner-status');$('header-date').textContent='PC PREVIEW'+(state.build?' · '+state.build:'');
 if(['tong-quan','he-thong'].includes(route)){previewPanel(target);archivePanel(target,route==='he-thong');if(route==='he-thong')schedulePanel(target);}
 else if(route==='lich-thi-dau'){table(target,['Giải','Ngày (VN nếu có giờ)','Giờ VN','Đội nhà','Đội khách','Trạng thái giờ'],fs.map(f=>[leagues[f.league],fixtureDay(f),fixtureClock(f),f.home,f.away,timeLabel(f)]));pendingPanel(target);}
 else if(route==='du-bao'){if(state.busy)e('p','Đang cập nhật nguồn; dữ liệu hiện tại là lượt trước.',target);if(Object.keys(state.errors||{}).length)e('p','Nguồn cập nhật không đầy đủ; xem Trang chủ để biết lỗi.',target);predictionTable(target,fs,ps,by,true);archivePanel(target);}
 else e('p','Chưa tích hợp phần lưu trữ, chấm điểm, báo cáo chính thức trong chế độ xem trước.',target,'panel pad-panel');return;}
 if(state.parent_checkpoint?.historical)e('p','NHÁNH LỊCH SỬ — không phải đầu hiện hành của kho nguồn.',target,'panel pad-panel');
 if(route==='tong-quan'){const grid=e('div',null,target,'stat-grid');[['Lịch giả đã lưu',fs.length],['Dự báo thử đã khóa',ps.length],['Dự báo chính thức',0],['Cập nhật tự động','Chờ quyền']].forEach(([k,v])=>{const c=e('div',null,grid,'panel stat-card');e('div',k,c,'stat-label');e('div',String(v),c,'stat-number');});automaticUpdatePanel(target);importPanel(target);}
 else if(route==='lich-thi-dau'){importPanel(target);table(target,['Giải','Ngày ICT','Giờ ICT','Vòng','Đội nhà','Đội khách'],fs.map(f=>[leagues[f.league],fixtureDay(f),fixtureClock(f),f.round??'UNKNOWN',f.home,f.away]));}
 else if(route==='du-bao'){predictionTable(target,fs,ps,by,false);}
 else if(route==='ket-qua'){outcomePanel(target,ps);table(target,['Giải','Trận','Tỷ số thử','Trạng thái'],(state.outcomes||[]).map(o=>[leagues[o.league],o.home+' – '+o.away,o.score?.join(' – '),o.status]));}
 else if(route==='danh-gia'){syntheticMetrics(target);historyCatalogPanel(target);}
 else if(route==='bao-cao'){
 const panel=e('section',null,target,'panel pad-panel'),r=state.reporting35;
 e('h2','Báo cáo tự động · 08:00 ICT (thử nghiệm)',panel);
 e('p','TEST_ONLY · Telegram OFF · Không có kết quả Official90. Giờ 08:00 là mặc định thử nghiệm, chưa duyệt vận hành.',panel);
 if(!r){e('p','Chưa có dữ liệu báo cáo.',panel);return;}
 e('p','Lịch tự động: '+r.scheduler+' | Số phiên bản đã lưu: '+r.revision_count,panel);
 if(r.error)e('p','Lỗi lịch báo cáo: cần kiểm tra trạng thái kho trước khi tiếp tục.',panel);
 if(!r.reports.length)e('p','Chưa đến kỳ hoặc chưa bật lịch tự động; tổng lịch UNKNOWN.',panel);
 for(const report of r.reports){const box=e('section',null,target,'panel pad-panel');e('h2',(report.report_type==='FORECAST'?'Dự báo ngày ':'Kết quả ngày ')+report.day+' ICT',box);e('p','Đã lưu: '+report.generated_at_utc+' | '+report.content.snapshot_status+' | Telegram OFF',box);e('pre',report.content.text,box,'report-text');e('p','Phiên bản: '+report.report_revision_id,box);}
 table(panel,['Kỳ','Phiên bản','Thời điểm ghi UTC'],r.history.slice(0,50).map(h=>[h.report_id,h.report_revision_id,h.generated_at_utc]));
 }
 else {const panel=e('section',null,target,'panel pad-panel');e('h2','Hệ thống và lưu bền',panel);e('p','Quyền thu nhận HOLD · Telegram OFF',panel);e('p','Checkpoint nội bộ: '+state.checkpoint.join(' / '),panel);table(panel,['Lý do loại/HOLD','Dòng','Fixture'],(state.holds||[]).map(x=>[x.reason,x.row==null?'—':x.row+1,x.fixture_id]));e('p','Neo local chống rollback nhầm; không phải bằng chứng H24/TSA/WORM.',panel);automaticUpdatePanel(target);const name=field(panel,'Tên file backup','text','TEST_BACKUP_01.sqlite');const b=e('button','Tạo bản sao kho giả',panel,'secondary-btn'),msg=e('p','',panel);b.onclick=async()=>{b.disabled=true;try{const d=await request('/api/backup',{method:'POST',headers:{'Content-Type':'application/json','X-Bacazo-Token':state.csrf},body:JSON.stringify({filename:name.value})});msg.textContent=JSON.stringify(d);}catch(err){msg.textContent=err.message;}finally{b.disabled=false;}};}
}
document.addEventListener('click',ev=>{const b=ev.target.closest('[data-route]');if(b&&names[b.dataset.route]){invalidateOutcome();route=b.dataset.route;history.replaceState(null,'',route==='ket-qua'?'#ket-qua':'/');render();}});render();refresh().catch(err=>{e('p',err.message,$('view'));});let polling=false;setInterval(async()=>{if(polling||mutationBusy)return;polling=true;const generation=syncGeneration,ticket=readIssued;try{if(!state){await refresh();return;}if(['SYNTHETIC_ONLY_NOT_ADMITTED','LIVE_CAPTURE_VIEW_NOT_ADMITTED'].includes(state.scope)){await refresh(true);return;}const x=await request('/api/preview-status');if(generation!==syncGeneration||ticket!==readIssued)return;if(disconnected||x.instance!==state.instance||x.version!==state.version||x.minute!==state.minute){await refresh();}}catch(err){if(generation===syncGeneration&&ticket===readIssued&&!disconnected){invalidateOutcome();disconnected=true;if(state?.scope==='SYNTHETIC_ONLY_NOT_ADMITTED')syncRequired=true;render();}}finally{polling=false;}},5000);
})();
