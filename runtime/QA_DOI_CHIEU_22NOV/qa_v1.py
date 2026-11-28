# -*- coding: utf-8 -*-
"""BALL20V2: isolated file-based DAILY REVIEW contract V1.

Two immutable daily JSON datasets + evidence hashes. Only reads source predictor;
never imports/calls DailyReviewCycleStore or writes the live B6 SQLite.
The QA HTTP adapter reuses the approved DAILY REVIEW HTML/CSS/layout.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone, timedelta
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import webbrowser

QA = Path(__file__).resolve().parent
ROOT = QA.parent
SOURCE = ROOT/'QA_BACAZO'/'clone'/'source'
PRED_FOLDER = QA/'DU_BAO_GIA_DINH'
RESULT_FOLDER = QA/'KET_QUA_THUC_TE'
EVIDENCE_FOLDER = QA/'CHUNG_CU'
ICT = timezone(timedelta(hours=7))
SCHEMA_PRED = 'BALL20V2_FORECAST_DAILY_V1'
SCHEMA_RESULT = 'BALL20V2_ACTUAL_DAILY_V1'
SCHEMA_MANIFEST = 'BALL20V2_DAILY_PAIR_SHA256_V1'
# All nineteen schedule leagues in R41. The current 22 Nov sample picks ten.
CODES = {
    'en':'en.1','es':'es.1','de':'de.1','it':'it.1','fr':'fr.1',
    'en.2':'en.2','de.2':'de.2','it.2':'it.2','en.3':'en.3','en.4':'en.4',
    'es.2':'es.2','fr.2':'fr.2','at.1':'at.1','be.1':'be.1','ch.1':'ch.1',
    'sco.1':'sco.1','tr.1':'tr.1','nl.1':'nl.1','pt.1':'pt.1'
}
APPROVED_LEAGUE_NAMES = {
    'en':'Premier League','en.2':'Championship','en.3':'League One','en.4':'League Two',
    'es':'La Liga','es.2':'Segunda División','de':'Bundesliga','de.2':'2. Bundesliga',
    'it':'Serie A','it.2':'Serie B','fr':'Ligue 1','fr.2':'Ligue 2',
    'nl.1':'Eredivisie','tr.1':'Süper Lig','at.1':'Austrian Bundesliga',
    'be.1':'First Division A','ch.1':'Swiss Super League',
    'sco.1':'Scottish Premiership','pt.1':'Primeira Liga'
}
ISO_DAY = re.compile(r'^20\d{2}-\d{2}-\d{2}$')
UTC_Z = re.compile(r'^20\d{2}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\dZ$')


def require(ok, code):
    if not ok:
        raise ValueError(code)


def jbytes(data):
    return (json.dumps(data,sort_keys=True,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')


def load(path):
    def no_dups(pairs):
        out={}
        for k,v in pairs:
            require(k not in out,'DUPLICATE_JSON_KEY')
            out[k]=v
        return out
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=no_dups,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('NONFINITE')))


def digest(data):
    return hashlib.sha256(jbytes(data)).hexdigest()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now_z():
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')


def parse_utc(value):
    require(isinstance(value,str) and UTC_Z.fullmatch(value),'BAD_UTC_OFFSET_FORMAT')
    return datetime.fromisoformat(value.replace('Z','+00:00'))


def check_day(day):
    require(isinstance(day,str) and ISO_DAY.fullmatch(day),'BAD_DATE_FORMAT')
    require(datetime.fromisoformat(day).date().isoformat()==day,'BAD_DATE')
    return day


def pair_key(row,day,season):
    identity={'season':season,'day_ict':day,'league_code':row['league_code'],
              'home':row['home'],'away':row['away'],'kickoff_utc':row['kickoff_utc']}
    return 'r41:'+digest(identity)


def fixture_input(day,path):
    seed=load(path)
    require(set(seed)=={'schema','day_ict','season','fixtures'} and seed['schema']=='BALL20V2_FIXTURE_INPUT_V1','BAD_FIXTURE_SCHEMA')
    require(check_day(seed['day_ict'])==day,'BAD_FIXTURE_DATE')
    require(re.fullmatch(r'20\d{2}-\d{2}',seed['season']),'BAD_SEASON')
    require(isinstance(seed['fixtures'],list) and 1<=len(seed['fixtures'])<=2000,'BAD_FIXTURE_COUNT')
    keys=set()
    for f in seed['fixtures']:
        require(isinstance(f,dict) and set(f)=={'league_code','league_name','home','away','kickoff_utc'},'BAD_FIXTURE_FIELDS')
        require(f['league_code'] in CODES and f['league_name']==APPROVED_LEAGUE_NAMES[f['league_code']],'BAD_LEAGUE')
        for name in ('home','away'):
            require(isinstance(f[name],str) and 1<=len(f[name])<=120 and f[name]==f[name].strip(),'BAD_TEAM')
        require(f['home']!=f['away'],'SAME_TEAM')
        require(parse_utc(f['kickoff_utc']).astimezone(ICT).date().isoformat()==day,'KICKOFF_NOT_VIETNAM_DAY')
        key=pair_key(f,day,seed['season'])
        require(key not in keys,'DUPLICATE_FIXTURE')
        keys.add(key)
    return seed


def write_once(path,obj):
    require(not path.exists(),'IMMUTABLE_DAY_ALREADY_EXISTS:'+path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Fail if trying to point the day file into anything other than QA's own folders.
    require(path.resolve().parent in (PRED_FOLDER.resolve(),RESULT_FOLDER.resolve(),EVIDENCE_FOLDER.resolve()), 'UNSAFE_TARGET_PATH')
    with path.open('xb') as out:
        out.write(jbytes(obj))
        out.flush()
        os.fsync(out.fileno())


def create_forecasts(day,fixture_file):
    seed=fixture_input(day,fixture_file)
    # Use the R41 *unmodified* implementation and pinned history ZIPs.
    sys.path[:0]=[str(SOURCE),str(SOURCE/'baseline')]
    from bacazo_scoreline import ScorelinePredictor
    from bacazo_scoreline.history import EXPECTED_ARCHIVE_SHA256
    history=[SOURCE/'data'/name for name in EXPECTED_ARCHIVE_SHA256]
    require(all(sha(p)==EXPECTED_ARCHIVE_SHA256[p.name] for p in history),'MODEL_HISTORY_HASH_MISMATCH')
    model=ScorelinePredictor.from_archives(history,verify_sha256=True,expected_leagues=20)
    generated=now_z()
    rows=[]
    for f in seed['fixtures']:
        result=model.predict(CODES[f['league_code']],f['home'],f['away'],day,top_n=3)
        require(result['status']=='PREVIEW_ONLY' and len(result['top_scores'])==3,'MODEL_NO_FORECAST')
        require(abs(sum(result['probabilities_1x2'].values())-1)<1e-7,'INVALID_PROBABILITY')
        rows.append({'fixture_id':pair_key(f,day,seed['season']), 'day_ict':day,
                     'season':seed['season'], 'league_code':f['league_code'],
                     'league_name':f['league_name'],'home':f['home'],'away':f['away'],
                     'kickoff_utc':f['kickoff_utc'],'computed_utc':generated,
                     'forecast_origin':'GIA_DINH',
                     'model':result['model'],'status':result['status'],
                     'probabilities_1x2':result['probabilities_1x2'],
                     'top_scores':result['top_scores'],
                     'data_quality':result['data_quality'],
                     'expected_goals':result['expected_goals']})
    out={'schema':SCHEMA_PRED,'day_ict':day,'timezone':'Asia/Ho_Chi_Minh',
         'generated_utc':generated,'mode':'GIA_DINH',
         'model_source':'QA_BACAZO/clone/source/bacazo_scoreline/engine.py',
         'history_sha256':{p.name:sha(p) for p in history},
         'fixture_input_sha256':sha(fixture_file),'count':len(rows),'rows':rows}
    write_once(PRED_FOLDER/f'{day}.json',out)
    return out


def create_results(day,input_file):
    preds=load(PRED_FOLDER/f'{day}.json')
    require(preds['schema']==SCHEMA_PRED,'FORECAST_REQUIRED')
    raw=load(input_file)
    require(set(raw)=={'schema','day_ict','provider_sources','matches'} and raw['schema']=='BALL20V2_RESULT_INPUT_V1' and raw['day_ict']==day,'BAD_RESULT_INPUT')
    sources=raw['provider_sources']
    require(isinstance(sources,list) and len(sources)>=2 and len({s['name'] for s in sources})==len(sources),'INSUFFICIENT_CROSSCHECK')
    for s in sources:
        require(set(s)=={'name','url','role'} and isinstance(s['url'],str) and s['url'].startswith('https://'),'BAD_SOURCE_REFERENCE')
    lookup={(x['league_code'],x['home'],x['away']):x for x in preds['rows']}
    require(len(lookup)==len(preds['rows']),'FORECAST_IDENTITY_DUPLICATE')
    seen=set();rows=[];observed=now_z()
    for r in raw['matches']:
        require(isinstance(r,dict) and set(r)=={'league_code','home','away','score90'},'BAD_RESULT_FIELDS')
        key=(r['league_code'],r['home'],r['away'])
        require(key in lookup and key not in seen,'RESULT_UNKNOWN_OR_DUPLICATE_FIXTURE')
        seen.add(key)
        score=r['score90']
        require(type(score) is list and len(score)==2 and all(type(x) is int and 0<=x<=100 for x in score),'BAD_SCORE90')
        f=lookup[key]
        require(parse_utc(observed)>=parse_utc(f['kickoff_utc'])+timedelta(minutes=90),'RESULT_TOO_EARLY')
        rows.append({'fixture_id':f['fixture_id'],'day_ict':day,'season':f['season'],
                     'league_code':f['league_code'],'league_name':f['league_name'],
                     'home':f['home'],'away':f['away'],'kickoff_utc':f['kickoff_utc'],
                     'status':'FINAL_90','score90':score,'observed_utc':observed,
                     'verification':'PUBLIC_SOURCE_CROSSCHECK',
                     'source_refs':sources})
    out={'schema':SCHEMA_RESULT,'day_ict':day,'timezone':'Asia/Ho_Chi_Minh',
         'observed_utc':observed,'result_input_sha256':sha(input_file),
         'count':len(rows),'rows':rows}
    write_once(RESULT_FOLDER/f'{day}.json',out)
    return out


def seal(day):
    paths={'forecast':PRED_FOLDER/f'{day}.json','result':RESULT_FOLDER/f'{day}.json'}
    for p in paths.values():require(p.is_file(),'DAY_FILE_MISSING')
    pred=load(paths['forecast']);result=load(paths['result'])
    validate_data(day,pred,result)
    doc={'schema':SCHEMA_MANIFEST,'day_ict':day,
         'files':{name:{'relative_path':str(p.relative_to(QA)).replace('\\','/'),'sha256':sha(p)} for name,p in paths.items()},
         'forecast_rows':len(pred['rows']),'result_rows':len(result['rows']),
         'joined_rows':len({x['fixture_id'] for x in pred['rows']} & {x['fixture_id'] for x in result['rows']}),
         'league_count':len({x['league_code'] for x in pred['rows']})}
    write_once(EVIDENCE_FOLDER/f'MANIFEST_{day}.json',doc)
    return doc


def validate_data(day,pred,result):
    require(pred['schema']==SCHEMA_PRED and result['schema']==SCHEMA_RESULT,'SCHEMA_VERSION_MISMATCH')
    require(pred['day_ict']==result['day_ict']==day,'DAY_MISMATCH')
    require(pred['timezone']==result['timezone']=='Asia/Ho_Chi_Minh','TIMEZONE_MISMATCH')
    require(pred['count']==len(pred['rows']) and result['count']==len(result['rows']),'COUNT_MISMATCH')
    require(pred['mode']=='GIA_DINH','MODE_UNEXPECTED')
    seen={}
    for p in pred['rows']:
        require(p['fixture_id']==pair_key(p,day,p['season']),'PREDICTION_FIXTURE_ID_INVALID')
        require(p['fixture_id'] not in seen,'DUPLICATE_PREDICTION_ID')
        require(parse_utc(p['kickoff_utc']).astimezone(ICT).date().isoformat()==day,'PREDICTION_DAY_MISMATCH')
        require(p['forecast_origin']=='GIA_DINH' and isinstance(p['computed_utc'],str),'PREDICTION_ORIGIN_MISSING')
        prob=p['probabilities_1x2']
        require(set(prob)=={'home_win','draw','away_win'} and all(type(x) in (float,int) and math.isfinite(x) and 0<=x<=1 for x in prob.values()) and abs(sum(prob.values())-1)<1e-7,'BAD_1X2')
        top=p['top_scores']
        require(len(top)==3 and len({(x['home_goals'],x['away_goals']) for x in top})==3,'BAD_TOP3')
        for x in top:
            require(type(x['home_goals']) is int and type(x['away_goals']) is int and x['score']==f"{x['home_goals']}-{x['away_goals']}" and 0<=x['probability']<=1,'BAD_TOP3_SCORE')
        seen[p['fixture_id']]=p
    scored=set()
    for r in result['rows']:
        require(r['fixture_id'] in seen and r['fixture_id'] not in scored,'ORPHAN_OR_DUPLICATE_RESULT')
        scored.add(r['fixture_id'])
        p=seen[r['fixture_id']]
        require(all(r[k]==p[k] for k in ('fixture_id','day_ict','season','league_code','league_name','home','away','kickoff_utc')),'CROSS_FOLDER_IDENTITY_CONFLICT')
        require(r['status']=='FINAL_90' and len(r['score90'])==2 and all(type(x) is int and 0<=x<=100 for x in r['score90']),'BAD_FINAL90')
        require(parse_utc(r['observed_utc'])>=parse_utc(r['kickoff_utc'])+timedelta(minutes=90),'FINAL90_TOO_EARLY')
        require(r['verification']=='PUBLIC_SOURCE_CROSSCHECK' and len(r['source_refs'])>=2,'RESULT_EVIDENCE_MISSING')
    return len(seen),len(scored)


def read_pair(day):
    check_day(day)
    path=EVIDENCE_FOLDER/f'MANIFEST_{day}.json'
    manifest=load(path)
    require(manifest['schema']==SCHEMA_MANIFEST and manifest['day_ict']==day,'MANIFEST_INVALID')
    paths={'forecast':PRED_FOLDER/f'{day}.json','result':RESULT_FOLDER/f'{day}.json'}
    for k,p in paths.items():
        item=manifest['files'][k]
        require(item['relative_path']==str(p.relative_to(QA)).replace('\\','/') and hmac.compare_digest(item['sha256'],sha(p)),'DATASET_HASH_MISMATCH_'+k.upper())
    pred,result=(load(paths[k]) for k in ('forecast','result'))
    n,m=validate_data(day,pred,result)
    require(n==manifest['forecast_rows'] and m==manifest['result_rows'] and m==manifest['joined_rows'],'MANIFEST_COUNTS_MISMATCH')
    return pred,result


def calculate(day,query):
    """Same query JSON shape as the approved B6.3 /api/daily-review reader."""
    pred,result=read_pair(day)
    parsed=parse_qs(query,keep_blank_values=True,strict_parsing=True,max_num_fields=6) if query else {}
    require(not(set(parsed)-{'end','days','league','status','page','quality'}) and all(len(v)==1 for v in parsed.values()),'QUERY_INVALID')
    q={k:v[0] for k,v in parsed.items()}
    end=check_day(q.get('end',day))
    require(end<=day,'FUTURE_PERIOD_NOT_AVAILABLE')
    days=q.get('days','1');require(days in ('1','7','30'),'BAD_DAYS_FILTER')
    page=q.get('page','1');require(page.isascii() and page.isdecimal() and 1<=int(page)<=10000,'BAD_PAGE')
    page=int(page)
    names=sorted({f['league_name'] for f in pred['rows']})
    league=q.get('league','all');status=q.get('status','all');quality=q.get('quality','all')
    require(league=='all' or league in names,'BAD_LEAGUE_FILTER')
    require(status in ('all','REVIEWED_FINAL_90','WAIT_RESULT','NO_PREDICTION','EXCLUDED','WAIT_RESULT_CONFLICT','WAIT_RESULT_VERIFICATION'),'BAD_STATUS_FILTER')
    require(quality in ('all','OK','WARNING','UNKNOWN'),'BAD_QUALITY_FILTER')
    result_by_id={r['fixture_id']:r for r in result['rows']}
    allrows=[]
    for p in pred['rows']:
        r=result_by_id.get(p['fixture_id']);score=r['score90'] if r else None
        state='REVIEWED_FINAL_90' if r else 'WAIT_RESULT'
        dq=p['data_quality'].get('status','UNKNOWN')
        if league!='all' and p['league_name']!=league or quality!='all' and dq!=quality or status!='all' and state!=status:continue
        if not(end>=p['day_ict'] and (datetime.fromisoformat(end)-datetime.fromisoformat(p['day_ict'])).days<int(days)):continue
        rank=next((i for i,x in enumerate(p['top_scores'],1) if score==[x['home_goals'],x['away_goals']]),0) if score else None
        actual='home_win' if score and score[0]>score[1] else 'away_win' if score and score[0]<score[1] else 'draw'
        picked=max(p['probabilities_1x2'],key=p['probabilities_1x2'].get)
        pick_label={'home_win':'1','draw':'X','away_win':'2'}[picked]
        forecast_text='Dự báo giả định: '+pick_label+' · Top 3: '+', '.join(x['score'] for x in p['top_scores'])
        allrows.append({'period_id':p['day_ict'],'league':p['league_name'],'home':p['home'],'away':p['away'],
                        'kickoff_utc':p['kickoff_utc'],'status':state,'reason':forecast_text,'score90':score,
                        'rank':rank,'correct_1x2':picked==actual if score else None,
                        'has_prediction':True,'quality':dq,
                        'warning_codes':[w['code'] for w in p['data_quality'].get('warnings',[]) if isinstance(w,dict) and isinstance(w.get('code'),str)],
                        '_prediction':p})
    allrows.sort(key=lambda x:(x['period_id'],x['kickoff_utc'],x['league'],x['home']),reverse=True)
    scored=[r for r in allrows if r['status']=='REVIEWED_FINAL_90']
    n=len(scored);total={'locked':len(allrows),'with_prediction':len(allrows),'scored':n,
        'excluded':0,'pending':len(allrows)-n,'no_prediction':0,'correct_1x2':sum(r['correct_1x2'] for r in scored),
        'top1':sum(r['rank']==1 for r in scored),'top2':sum(0<r['rank']<=2 for r in scored),'top3':sum(r['rank']>0 for r in scored),
        'brier':None,'log_loss':None}
    if n:
        brier=loss=0.0
        for r in scored:
            score=r['score90'];actual='home_win' if score[0]>score[1] else 'away_win' if score[0]<score[1] else 'draw'
            probs=r['_prediction']['probabilities_1x2']
            brier+=sum((v-(k==actual))**2 for k,v in probs.items())
            loss-=math.log(max(probs[actual],1e-15))
        total.update(brier=brier/n,log_loss=loss/n)
    for row in allrows:row.pop('_prediction')
    from_day=(datetime.fromisoformat(end)-timedelta(days=int(days)-1)).date().isoformat()
    periods=[{'period_id':day,'status':'SUMMARY','unknown_time_count':0,
              'source_count':len(result['rows'][0]['source_refs']) if result['rows'] else 0,
              'locked_count':len(pred['rows'])}] if from_day<=day<=end else []
    return {'scope':'QA_LOCAL_STATISTICS','official':False,'periods':periods,'totals':total,
            'rows':allrows[(page-1)*100:page*100],'page':page,'page_size':100,'row_count':len(allrows),
            'history_added_count':0,'audit_events':[{'created_utc':result['observed_utc'],'event':'DU_BAO_VA_KET_QUA_DA_GHEP_'+str(len(result_by_id))}],
            'storage':{'status':'JSON_V1_TWO_FOLDERS','last_error':None,'official':False},
            'leagues':names}


def serve(day,port,open_browser):
    check_day(day)
    read_pair(day)
    token=secrets.token_hex(24)
    rootweb=SOURCE/'web'
    original_html=(rootweb/'daily-review.html').read_text(encoding='utf-8')
    original_js=(rootweb/'assets'/'daily-review.js').read_text(encoding='utf-8')
    # Text-only QA labels. HTML structure and CSS remain byte-for-byte from R41.
    day_human=day[8:10]+'/'+day[5:7]+'/'+day[:4]
    html=original_html.replace('Đối chiếu dự báo và kết quả · PREVIEW_ONLY · official=false',
        'Kiểm tra bộ định dạng ngày '+day_human+' · Dự báo giả định và kết quả thật · official=false')
    html=html.replace('Thống kê đối chiếu cục bộ · PREVIEW_ONLY · official=false',
        'Thống kê đối chiếu cục bộ · Dữ liệu riêng 2 thư mục · official=false')
    html=html.replace('<summary>Kỳ khóa</summary>','<summary>Kỳ dữ liệu</summary>')
    js=original_js.replace('Tổng số trận đã khóa','Số trận trong bộ kiểm tra')
    js=js.replace('trận đã khóa','trận trong bộ kiểm tra').replace("'Số khóa'","'Số trận'")
    js=js.replace('Chưa có trận đã khóa trong kỳ đã chọn.','Chưa có trận thuộc kỳ đã chọn.')
    js=js.replace('Không có kỳ khóa đã lưu','Không có kỳ dữ liệu')
    css=(rootweb/'assets'/'styles.css').read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,format,*args):
            pass
        def send(self,status,body,ctype='application/json; charset=utf-8'):
            self.send_response(status)
            self.send_header('Content-Type',ctype)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)
        def do_POST(self):
            self.send(405,b'{"error":"READ_ONLY"}')
        def do_GET(self):
            url=urlsplit(self.path)
            if url.path in ('/','/index.html'):
                self.send_response(302);self.send_header('Location','/daily-review');self.end_headers();return
            if url.path in ('/daily-review','/daily-review/'):
                self.send(200,html.encode('utf-8'),'text/html; charset=utf-8');return
            if url.path=='/assets/styles.css':
                self.send(200,css,'text/css; charset=utf-8');return
            if url.path=='/assets/daily-review.js':
                self.send(200,js.encode('utf-8'),'application/javascript; charset=utf-8');return
            if url.path=='/api/daily-review/session':
                self.send(200,jbytes({'online':True,'instance':token,'scope':'QA_LOCAL_STATISTICS','official':False}));return
            if url.path=='/api/daily-review':
                if not hmac.compare_digest(self.headers.get('X-Bacazo-Token',''),token):
                    self.send(403,b'{"error":"TOKEN_REQUIRED"}');return
                try:self.send(200,jbytes(calculate(day,url.query)))
                except (ValueError,TypeError,KeyError,OSError,OverflowError):
                    self.send(422,b'{"error":"B62_QA_DATA_OR_FILTER_INVALID"}')
                return
            self.send(404,b'{"error":"NOT_FOUND"}')

    srv=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    print(f'BALL20 R41 QA DOI CHIEU 22/11 | http://127.0.0.1:{port}/daily-review',flush=True)
    print('READ ONLY | Hai thu muc JSON rieng | KHONG DUNG 18778, 8778 | Ctrl+C de dong.',flush=True)
    if open_browser:
        webbrowser.open(f'http://127.0.0.1:{port}/daily-review')
    try:srv.serve_forever(poll_interval=.25)
    except KeyboardInterrupt:pass
    finally:srv.server_close()


def main(argv=None):
    p=argparse.ArgumentParser(description='R41 file-based 2-folder QA comparison. No B6 live writes.')
    p.add_argument('command',choices=('forecast','results','seal','check','serve','build-all'))
    p.add_argument('--date',default='2026-11-22')
    p.add_argument('--input',type=Path)
    p.add_argument('--port',type=int,default=18779)
    p.add_argument('--open-browser',action='store_true')
    args=p.parse_args(argv);day=check_day(args.date)
    try:
        if args.command=='forecast':
            out=create_forecasts(day,args.input or QA/'DAU_VAO'/f'lich_tran_{day}.json')
            print('PREDICTIONS_CREATED',out['count'])
        elif args.command=='results':
            out=create_results(day,args.input or QA/'DAU_VAO'/f'ket_qua_{day}.json')
            print('RESULTS_CREATED',out['count'])
        elif args.command=='seal':
            print('SEALED',seal(day))
        elif args.command=='build-all':
            create_forecasts(day,QA/'DAU_VAO'/f'lich_tran_{day}.json')
            create_results(day,QA/'DAU_VAO'/f'ket_qua_{day}.json')
            print('SEALED',seal(day))
        elif args.command=='check':
            p,r=read_pair(day);d=calculate(day,'days=1')
            print('QA_CHECK_PASS',json.dumps({'leagues':len(d['leagues']),'predictions':p['count'],'actual_results':r['count'],
                    'scored':d['totals']['scored'],'top1':d['totals']['top1'],'top3':d['totals']['top3'],
                    'correct_1x2':d['totals']['correct_1x2']},ensure_ascii=False))
        elif args.command=='serve':
            require(1024<=args.port<=65535,'BAD_PORT')
            serve(day,args.port,args.open_browser)
        return 0
    except (OSError,ValueError,KeyError,TypeError,ImportError) as exc:
        print('QA_ERROR',type(exc).__name__,str(exc),file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
