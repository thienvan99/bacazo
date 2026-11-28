# -*- coding: utf-8 -*-
"""BALL20 R41 23U: append-only pre-kickoff forecast / independently verified 90' result QA.

This is NOT a B6 lock or admission. Does not touch production, B6 SQLite or code
in SCORELINE-01. An auto lookup can be held if two sources do not agree.
"""
from __future__ import annotations
import argparse, concurrent.futures, hashlib, hmac, json, math, os, re, secrets, sys, threading, time, urllib.request, webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import parse_qs,urlsplit

ME=Path(__file__).resolve().parent
QA22=ME.parent/'QA_DOI_CHIEU_22NOV'
sys.path.insert(0,str(QA22))
import qa_v1 as old
ROOT=ME.parent
PRED=ME/'DU_BAO_DA_LUU'
ACTUAL=ME/'KET_QUA_THUC_TE'
EVIDENCE=ME/'CHUNG_CU'
ICT=old.ICT
DAY='2026-11-24'
LEAGUE_ESPN={'en':'eng.1','es':'esp.1','it':'ita.1','es.2':'esp.2','fr.2':'fra.2','tr.1':'tur.1'}
# Provider spelling is not guessed or matched fuzzily. All permitted aliases are explicit.
ALIASES={
 'Brentford':('Brentford','Brentford FC'), 'Everton':('Everton','Everton FC'),
 'Monza':('Monza','AC Monza','AC Monza 1912'), 'Fiorentina':('Fiorentina','ACF Fiorentina'),
 'Levante':('Levante','Levante UD'), 'Elche':('Elche','Elche CF'),
 'Istanbul Basaksehir':('Istanbul Basaksehir','İstanbul Başakşehir','Basaksehir FK','İstanbul Başakşehir FK','Basaksehir'),
 'Corum FK':('Corum FK','Çorum FK','Corum','Çorum'),
 'AD Ceuta FC':('AD Ceuta FC','AD Ceuta','Ceuta'), 'UD Almeria':('UD Almería','UD Almeria','Almeria','Almería'),
 'Sochaux':('Sochaux','FC Sochaux','FC Sochaux-Montbéliard'),
 'Dunkerque':('Dunkerque','USL Dunkerque','USL Dunkerque FC'),
}


def require(x,code): old.require(x,code)
def load(p):return old.load(p)
def sha(p):return old.sha(p)
def now():return datetime.now(timezone.utc)
def now_z():return old.now_z()
def z(t):return t.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
def write_once(path,payload):
    require(path.resolve().is_relative_to(ME.resolve()),'UNSAFE_TARGET')
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb') as stream:
        stream.write(old.jbytes(payload));stream.flush();os.fsync(stream.fileno())

def clean(x):
    require(isinstance(x,str),'INVALID_TEAM_NAME')
    return re.sub(r'\s+',' ',x.strip()).casefold()

def name_ok(source,expected):
    return clean(source) in {clean(a) for a in ALIASES.get(expected,(expected,))}

def create_forecasts(day=DAY, clock=None):
    require(day==DAY,'ONLY_PREPARED_24NOV')
    fixturefile=ME/'DAU_VAO'/f'lich_tran_{day}.json'
    seed=old.fixture_input(day,fixturefile)
    capture=clock or now()
    require(capture.tzinfo is not None and capture.utcoffset() is not None,'NAIVE_CLOCK')
    capture=capture.astimezone(timezone.utc)
    for f in seed['fixtures']:
        require(capture<old.parse_utc(f['kickoff_utc']),'PRE_MATCH_CUTOFF_ALREADY_PASSED:'+f['home'])
    target=PRED/f'{day}.json'
    require(not target.exists(),'FORECAST_ALREADY_SAVED')
    source=old.SOURCE
    sys.path[:0]=[str(source),str(source/'baseline')]
    from bacazo_scoreline import ScorelinePredictor
    from bacazo_scoreline.history import EXPECTED_ARCHIVE_SHA256
    histories=[source/'data'/n for n in EXPECTED_ARCHIVE_SHA256]
    require(all(sha(p)==EXPECTED_ARCHIVE_SHA256[p.name] for p in histories),'MODEL_HISTORY_CHANGED')
    model=ScorelinePredictor.from_archives(histories,verify_sha256=True,expected_leagues=20)
    rows=[]
    for f in seed['fixtures']:
        outcome=model.predict(old.CODES[f['league_code']],f['home'],f['away'],day,top_n=3)
        require(outcome['status']=='PREVIEW_ONLY' and len(outcome['top_scores'])==3,'MODEL_INCOMPLETE')
        rows.append({**f,'fixture_id':old.pair_key(f,day,seed['season']), 'day_ict':day,'season':seed['season'],
            'computed_utc':z(capture),'forecast_origin':'CAPTURED_PRE_KICKOFF',
            'model':outcome['model'],'status':outcome['status'],
            'probabilities_1x2':outcome['probabilities_1x2'],'top_scores':outcome['top_scores'],
            'data_quality':outcome['data_quality'],'expected_goals':outcome['expected_goals']})
    require(now()<min(old.parse_utc(f['kickoff_utc']) for f in seed['fixtures']),'FORECAST_FINISHED_AFTER_EARLIEST_KICKOFF')
    doc={'schema':'BALL20V2_FORECAST_DAILY_V1','day_ict':day,'timezone':'Asia/Ho_Chi_Minh',
        'generated_utc':z(capture),'mode':'CAPTURED_PRE_KICKOFF',
        'model_source':'QA_BACAZO/clone/source/bacazo_scoreline/engine.py',
        'history_sha256':{p.name:sha(p) for p in histories},
        'fixture_input_sha256':sha(fixturefile),'count':len(rows),'rows':rows}
    write_once(target,doc)
    write_once(EVIDENCE/f'MANIFEST_DU_BAO_{day}.json',
        {'schema':'BALL20V2_FORECAST_CAPTURE_SHA256_V1','day_ict':day,'forecast_sha256':sha(target),
         'fixture_input_sha256':sha(fixturefile),'captured_utc':z(capture),'count':len(rows)})
    return doc


def validated_forecast(day=DAY):
    require(day==DAY,'ONLY_PREPARED_24NOV')
    p=PRED/f'{day}.json'
    proof=load(EVIDENCE/f'MANIFEST_DU_BAO_{day}.json')
    require(hmac.compare_digest(sha(p),proof['forecast_sha256']),'FORECAST_HASH_CHANGED')
    doc=load(p)
    require(doc['schema']=='BALL20V2_FORECAST_DAILY_V1' and doc['mode']=='CAPTURED_PRE_KICKOFF','BAD_FORECAST_DOCUMENT')
    require(doc['count']==len(doc['rows']) and doc['day_ict']==day,'COUNT_OR_DAY_WRONG')
    seen=set()
    for r in doc['rows']:
        require(r['fixture_id']==old.pair_key(r,day,r['season']) and r['fixture_id'] not in seen,'BAD_FIXTURE_ID')
        seen.add(r['fixture_id'])
        require(old.parse_utc(r['computed_utc'])<old.parse_utc(r['kickoff_utc']),'PREDICTION_AFTER_KICKOFF')
        require(old.parse_utc(r['kickoff_utc']).astimezone(ICT).date().isoformat()==day,'WRONG_ICAL_DAY')
        probs=r['probabilities_1x2']
        require(set(probs)=={'home_win','draw','away_win'} and abs(sum(probs.values())-1)<1e-7,'BAD_PROBS')
        require(len(r['top_scores'])==3,'BAD_TOP3')
    return doc


def read_results(day=DAY):
    pred=validated_forecast(day)
    out={}
    for p in pred['rows']:
        path=ACTUAL/day/(p['fixture_id'][4:]+'.json')
        manifest=EVIDENCE/day/(p['fixture_id'][4:]+'.sha256.json')
        if not path.exists():
            require(not manifest.exists(),'RESULT_HASH_WITHOUT_ROW');continue
        require(manifest.is_file(),'ROW_WITHOUT_RESULT_HASH')
        require(hmac.compare_digest(load(manifest)['sha256'],sha(path)),'RESULT_HASH_MISMATCH')
        item=load(path)
        require(item['schema']=='BALL20V2_RESULT_ROW_V1' and item['fixture_id']==p['fixture_id'],'BAD_RESULT_ID')
        require(item['status']=='FINAL_90' and item['score90'] and len(item['score90'])==2,'BAD_FINAL_SCORE')
        require(all(type(s) is int and 0<=s<=100 for s in item['score90']),'BAD_SCORE_TYPE')
        require(len(item['source_refs'])==2 and item['source_refs'][0]['name']!=item['source_refs'][1]['name'],'MISSING_CROSSCHECK')
        require(old.parse_utc(item['observed_utc'])>=old.parse_utc(p['kickoff_utc'])+timedelta(minutes=110),'EARLY_RESULT')
        out[p['fixture_id']]=item
    return pred,out


def read_json_https(url,timeout=8,fetch=None):
    require(url.startswith('https://site.api.espn.com/apis/site/v2/sports/soccer/') or url.startswith('https://www.thesportsdb.com/api/v1/json/123/eventsday.php?'), 'UNAPPROVED_RESULTS_URL')
    if fetch: return fetch(url)
    req=urllib.request.Request(url,headers={'User-Agent':'BALL20-R41-QA/1.0','Accept':'application/json'})
    with urllib.request.urlopen(req,timeout=timeout) as reply:
        require(reply.status==200,'HTTP_NON_200')
        raw=reply.read(2_000_001)
        require(len(raw)<=2_000_000,'RESPONSE_TOO_LARGE')
        return json.loads(raw)


def guess_espn(p,event):
    """Only an exact home/away alias match + UTC kickoff within 20min is accepted."""
    try:
        raw=str(event['date'])
        if not raw.endswith('Z'):return None
        date=datetime.fromisoformat(raw.replace('Z','+00:00'))
        if date.utcoffset()!=timedelta(0):return None
        if abs((date-old.parse_utc(p['kickoff_utc'])).total_seconds())>1200:return None
        st=event['status']['type']
        if st.get('completed') is not True:return None
        kind=str(st.get('name','')).upper()
        if not (kind in ('STATUS_FINAL','STATUS_FULL_TIME','STATUS_FINAL_TIME') or kind.endswith('_FINAL')):return None
        detail=(' '.join(str(st.get(x,'')) for x in ('description','shortDetail','detail'))).upper()
        if any(x in detail for x in ('PENALT','EXTRA TIME','AFTER EXTRA','AET','SHOOTOUT')):return None
        comps=event['competitions']
        if len(comps)!=1:return None
        participants=comps[0]['competitors']
        if len(participants)!=2:return None
        by_side={c['homeAway']:c for c in participants}
        if set(by_side)!={'home','away'}:return None
        def team(c):return c['team'].get('displayName') or c['team'].get('name')
        if not name_ok(team(by_side['home']),p['home']) or not name_ok(team(by_side['away']),p['away']):return None
        score=[int(by_side[x]['score']) for x in ('home','away')]
        if any(str(score[i])!=str(by_side[k]['score']) for i,k in enumerate(('home','away'))):return None
        return score
    except (KeyError,IndexError,TypeError,ValueError,OverflowError):return None


def guess_sdb(p,event):
    try:
        if not name_ok(event['strHomeTeam'],p['home']) or not name_ok(event['strAwayTeam'],p['away']):return None
        status=str(event.get('strStatus') or '').strip().casefold()
        if status not in {'match finished','ft','full time','finished','full-time','final'}:return None
        timez=event.get('strTimestamp')
        if not isinstance(timez,str) or not (timez.endswith('Z') or timez.endswith('+00:00')):return None
        stamp=datetime.fromisoformat(timez.replace('Z','+00:00'))
        if stamp.utcoffset()!=timedelta(0):return None
        if abs((stamp-old.parse_utc(p['kickoff_utc'])).total_seconds())>1200:return None
        score=[int(event[x]) for x in ('intHomeScore','intAwayScore')]
        if any(str(score[i])!=str(event[k]) for i,k in enumerate(('intHomeScore','intAwayScore'))):return None
        return score
    except (KeyError,IndexError,TypeError,ValueError,OverflowError):return None


def provider_readings(forecasts,fetch=None):
    """Read two unrelated public services. If unavailable, return no verified row."""
    urls={}
    for p in forecasts:
        # Matches on UTC 23/11 at night, cross day 24/11 HCM.
        code=LEAGUE_ESPN.get(p['league_code'])
        if code:
            d=old.parse_utc(p['kickoff_utc']).strftime('%Y%m%d')
            urls[('espn',code,d)]=f'https://site.api.espn.com/apis/site/v2/sports/soccer/{code}/scoreboard?dates={d}'
    urls[('sdb','global','2026-11-23')]='https://www.thesportsdb.com/api/v1/json/123/eventsday.php?d=2026-11-23&s=Soccer'
    outputs={};errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures={pool.submit(read_json_https,u,8,fetch):k for k,u in urls.items()}
        for future,k in futures.items():
            try:outputs[k]=future.result()
            except (OSError,ValueError,TimeoutError,KeyError,TypeError,urllib.error.URLError) as exc:
                errors.append({'source':k[0],'league':k[1],'reason':type(exc).__name__})
    matched={}
    for p in forecasts:
        if now()<old.parse_utc(p['kickoff_utc'])+timedelta(minutes=110):continue
        d=old.parse_utc(p['kickoff_utc']).strftime('%Y%m%d');code=LEAGUE_ESPN[p['league_code']]
        esp=outputs.get(('espn',code,d),{});sdb=outputs.get(('sdb','global','2026-11-23'),{})
        a=[guess_espn(p,e) for e in (esp.get('events') or [])] if type(esp)==dict else []
        b=[guess_sdb(p,e) for e in (sdb.get('events') or [])] if type(sdb)==dict else []
        a=[x for x in a if x is not None];b=[x for x in b if x is not None]
        if len(a)==1 and len(b)==1 and a[0]==b[0]:
            matched[p['fixture_id']]=({'score90':a[0],
                'source_refs':[
                   {'name':'ESPN','url':urls[('espn',code,d)]},
                   {'name':'TheSportsDB','url':urls[('sdb','global','2026-11-23')]}
                ]})
    return matched,errors


def collect(day=DAY,fetch=None):
    pred,existing=read_results(day)
    outstanding=[p for p in pred['rows'] if p['fixture_id'] not in existing and now()>=old.parse_utc(p['kickoff_utc'])+timedelta(minutes=110)]
    if not outstanding:return {'new':0,'verified':len(existing),'remaining':pred['count']-len(existing),'errors':[]}
    matched,errors=provider_readings(outstanding,fetch=fetch)
    added=0
    for p in outstanding:
        r=matched.get(p['fixture_id'])
        if not r:continue
        stamp=now_z();key=p['fixture_id'][4:]
        row={'schema':'BALL20V2_RESULT_ROW_V1','fixture_id':p['fixture_id'],
            'day_ict':day,'season':p['season'],'league_code':p['league_code'],
            'league_name':p['league_name'],'home':p['home'],'away':p['away'],'kickoff_utc':p['kickoff_utc'],
            'status':'FINAL_90','score90':r['score90'],'observed_utc':stamp,
            'verification':'TWO_INDEPENDENT_PUBLIC_SOURCES','source_refs':r['source_refs']}
        target=ACTUAL/day/(key+'.json')
        if target.exists():continue
        write_once(target,row)
        write_once(EVIDENCE/day/(key+'.sha256.json'),{'schema':'BALL20V2_RESULT_SHA256_V1',
            'fixture_id':p['fixture_id'],'sha256':sha(target),'saved_utc':stamp})
        added+=1
    pred,actual=read_results(day)
    daily_file=ACTUAL/f'{day}.json'
    daily_hash=EVIDENCE/f'MANIFEST_KET_QUA_{day}.json'
    if daily_file.exists():
        require(daily_hash.exists(),'FINAL_DAILY_MANIFEST_MISSING')
        require(hmac.compare_digest(load(daily_hash)['sha256'],sha(daily_file)),'FINAL_DAILY_HASH_MISMATCH')
    if len(actual)==pred['count'] and not daily_file.exists():
        output={'schema':'BALL20V2_ACTUAL_DAILY_V1','day_ict':day,'timezone':'Asia/Ho_Chi_Minh',
            'observed_utc':now_z(),'count':len(actual),'rows':[actual[p['fixture_id']] for p in pred['rows']]}
        write_once(ACTUAL/f'{day}.json',output)
        write_once(EVIDENCE/f'MANIFEST_KET_QUA_{day}.json',{'sha256':sha(ACTUAL/f'{day}.json'),'day_ict':day})
    return {'new':added,'verified':len(actual),'remaining':pred['count']-len(actual),'errors':errors}


def calculate(day=DAY,query=''):
    pred,actual=read_results(day)
    parsed=parse_qs(query,keep_blank_values=True,strict_parsing=True,max_num_fields=6) if query else {}
    require(not(set(parsed)-{'end','days','league','status','page','quality'}) and all(len(v)==1 for v in parsed.values()),'BAD_QUERY')
    q={k:v[0] for k,v in parsed.items()}
    end=old.check_day(q.get('end',day))
    require(end<=day,'BAD_END')
    days=q.get('days','1');require(days in ('1','7','30'),'BAD_DAYS')
    page=q.get('page','1');require(page.isdecimal() and 1<=int(page)<=10000,'BAD_PAGE');page=int(page)
    names=sorted({p['league_name'] for p in pred['rows']})
    league=q.get('league','all');status=q.get('status','all');quality=q.get('quality','all')
    require(league=='all' or league in names,'BAD_LEAGUE_FILTER')
    require(status in ('all','REVIEWED_FINAL_90','WAIT_RESULT','NO_PREDICTION','EXCLUDED','WAIT_RESULT_CONFLICT','WAIT_RESULT_VERIFICATION'),'BAD_STATUS')
    require(quality in ('all','OK','WARNING','UNKNOWN'),'BAD_QUALITY')
    rows=[]
    for p in pred['rows']:
        a=actual.get(p['fixture_id'])
        state='REVIEWED_FINAL_90' if a else 'WAIT_RESULT'
        dq=p['data_quality'].get('status','UNKNOWN')
        if league!='all' and p['league_name']!=league:continue
        if quality!='all' and dq!=quality:continue
        if status!='all' and state!=status:continue
        if not(end>=day and (datetime.fromisoformat(end)-datetime.fromisoformat(day)).days<int(days)):continue
        score=a['score90'] if a else None
        rank=next((i for i,v in enumerate(p['top_scores'],1) if score==[v['home_goals'],v['away_goals']]),0) if score else None
        pick=max(p['probabilities_1x2'],key=p['probabilities_1x2'].get)
        actual1='home_win' if score and score[0]>score[1] else 'away_win' if score and score[0]<score[1] else 'draw'
        rows.append({'period_id':day,'league':p['league_name'],'home':p['home'],'away':p['away'],
            'kickoff_utc':p['kickoff_utc'],'status':state,
            'reason':'Dự báo đã lưu: '+{'home_win':'1','draw':'X','away_win':'2'}[pick]+' · Top 3: '+', '.join(x['score'] for x in p['top_scores']),
            'score90':score,'rank':rank,'correct_1x2':pick==actual1 if score else None,
            'has_prediction':True,'quality':dq,'warning_codes':[w['code'] for w in p['data_quality'].get('warnings',[]) if isinstance(w,dict) and isinstance(w.get('code'),str)],
            '_prediction':p})
    rows.sort(key=lambda x:(x['kickoff_utc'],x['league'],x['home']))
    scored=[r for r in rows if r['status']=='REVIEWED_FINAL_90']
    n=len(scored)
    total={'locked':len(rows),'with_prediction':len(rows),'scored':n,'excluded':0,'pending':len(rows)-n,'no_prediction':0,
        'correct_1x2':sum(r['correct_1x2'] for r in scored),'top1':sum(r['rank']==1 for r in scored),
        'top2':sum(0<r['rank']<=2 for r in scored),'top3':sum(r['rank']>0 for r in scored),
        'brier':None,'log_loss':None}
    if n:
        brier=loss=0.0
        for r in scored:
            score=r['score90'];actual1='home_win' if score[0]>score[1] else 'away_win' if score[0]<score[1] else 'draw'
            probs=r['_prediction']['probabilities_1x2']
            brier+=sum((v-(k==actual1))**2 for k,v in probs.items())
            loss-=math.log(max(probs[actual1],1e-15))
        total.update(brier=brier/n,log_loss=loss/n)
    for r in rows:r.pop('_prediction')
    return {'scope':'QA_PREMATCH_STATISTICS','official':False,'periods':[{'period_id':day,'status':'SUMMARY','unknown_time_count':0,
        'source_count':2 if n else 0,'locked_count':pred['count']}],
        'totals':total,'rows':rows[(page-1)*100:page*100], 'page':page,'page_size':100,
        'row_count':len(rows),'history_added_count':0,
        'audit_events':[{'created_utc':pred['generated_utc'],'event':'DU_BAO_DA_LUU_TRUOC_KICKOFF'},
          {'created_utc':now_z(),'event':'KET_QUA_DA_XAC_MINH_'+str(len(actual))}],
        'storage':{'status':f'2_THU_MUC_JSON_V1 · Đã xác minh {len(actual)}/{pred["count"]}',
                   'last_error':None,'official':False},'leagues':names}


_LAST_CHECK=0.0
_CHECK_LOCK=threading.Lock()
_DIAGNOSTICS={'new':0,'verified':0,'remaining':0,'errors':[]}
def refresh_results(min_seconds=600):
    global _LAST_CHECK,_DIAGNOSTICS
    with _CHECK_LOCK:
        if time.monotonic()-_LAST_CHECK<min_seconds:return _DIAGNOSTICS
        _LAST_CHECK=time.monotonic()
        try:_DIAGNOSTICS=collect()
        except (OSError,ValueError,KeyError,TypeError,ImportError) as exc:
            _DIAGNOSTICS={'new':0,'verified':len(read_results()[1]),
                         'remaining':'UNKNOWN','errors':[{'source':'QA','reason':type(exc).__name__}]}
        return _DIAGNOSTICS


def serve(port=18780,open_browser=True):
    validated_forecast()
    token=secrets.token_hex(24)
    rootweb=old.SOURCE/'web'
    html=(rootweb/'daily-review.html').read_text(encoding='utf-8').replace('Đối chiếu dự báo và kết quả · PREVIEW_ONLY · official=false',
        'Đối chiếu 24/11 · Dự báo đã lưu trước giờ đấu · Kết quả xác minh độc lập')
    html=html.replace('Thống kê đối chiếu cục bộ · PREVIEW_ONLY · official=false',
        'Thống kê 24/11 · Hai thư mục riêng · official=false')
    html=html.replace('<summary>Kỳ khóa</summary>','<summary>Kỳ dữ liệu</summary>')
    js=(rootweb/'assets'/'daily-review.js').read_text(encoding='utf-8')
    js=js.replace('Tổng số trận đã khóa','Số trận có dự báo lưu').replace('trận đã khóa','trận có dự báo lưu')
    js=js.replace('Chưa có trận đã khóa trong kỳ đã chọn.','Chưa có trận trong kỳ đã chọn.')
    # Trigger existing UI load on a timer; no DOM/CSS changes.
    js=js.replace('load();\n})();','load();setInterval(()=>{if(!document.hidden)load();},120000);\n})();')
    css=(rootweb/'assets'/'styles.css').read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send(self,code,body,ctype='application/json; charset=utf-8'):
            self.send_response(code)
            for k,v in {'Content-Type':ctype,'Content-Length':str(len(body)),
                        'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
                        'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"}.items():self.send_header(k,v)
            self.end_headers();self.wfile.write(body)
        def do_POST(self):self.send(405,b'{"error":"READ_ONLY"}')
        def do_GET(self):
            u=urlsplit(self.path)
            if u.path in ('/','/index.html'):
                self.send_response(302);self.send_header('Location','/daily-review');self.end_headers();return
            if u.path in ('/daily-review','/daily-review/'):
                self.send(200,html.encode(),'text/html; charset=utf-8');return
            if u.path=='/assets/styles.css':self.send(200,css,'text/css; charset=utf-8');return
            if u.path=='/assets/daily-review.js':self.send(200,js.encode(),'application/javascript; charset=utf-8');return
            if u.path=='/api/daily-review/session':
                self.send(200,old.jbytes({'online':True,'instance':token,'scope':'QA_PREMATCH_STATISTICS','official':False}));return
            if u.path=='/api/daily-review':
                if not hmac.compare_digest(self.headers.get('X-Bacazo-Token',''),token):
                    self.send(403,b'{"error":"TOKEN_REQUIRED"}');return
                # Non-blocking refresh thread, so page can display WAIT_RESULT immediately.
                threading.Thread(target=refresh_results,daemon=True).start()
                try:self.send(200,old.jbytes(calculate(query=u.query)))
                except (ValueError,TypeError,KeyError,OSError):self.send(422,b'{"error":"DATA_VALIDATION_FAILED"}')
                return
            if u.path=='/api/qa-diag':
                self.send(200,old.jbytes(_DIAGNOSTICS));return
            self.send(404,b'{"error":"NOT_FOUND"}')
    svr=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    print(f'BALL20 23U 24/11 QA: http://127.0.0.1:{port}/daily-review',flush=True)
    print('FORECAST SNAPSHOT immutable. Automatic 2-source FT verification; WAIT if not verified.',flush=True)
    threading.Thread(target=refresh_results,daemon=True).start()
    if open_browser:webbrowser.open(f'http://127.0.0.1:{port}/daily-review')
    try:svr.serve_forever(poll_interval=.25)
    except KeyboardInterrupt:pass
    finally:svr.server_close()


def main(argv=None):
    ap=argparse.ArgumentParser()
    ap.add_argument('command',choices=('forecast','collect','check','serve'))
    ap.add_argument('--port',type=int,default=18780)
    ap.add_argument('--open-browser',action='store_true')
    args=ap.parse_args(argv)
    try:
        if args.command=='forecast':print('SAVED',create_forecasts()['count'])
        elif args.command=='collect':print(json.dumps(collect(),ensure_ascii=False))
        elif args.command=='check':
            d=calculate()
            print('PASS',json.dumps({'predictions':d['totals']['with_prediction'],
                     'verified_results':d['totals']['scored'],'pending':d['totals']['pending']},ensure_ascii=False))
        elif args.command=='serve':
            require(1024<=args.port<=65535,'BAD_PORT');serve(args.port,args.open_browser)
        return 0
    except (OSError,ValueError,KeyError,TypeError,ImportError) as err:
        print('QA_23U_ERROR',type(err).__name__,str(err),file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
