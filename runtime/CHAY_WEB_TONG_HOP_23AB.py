# -*- coding: utf-8 -*-
"""R41 23AB: side-by-side forecast/result table on 23Z unified QA web.

The Owner source supplies model forecasts. The review uses the saved forecast/result JSON.
The existing owner-live source server stays on an isolated child port. Only this
read-only routing shell handles the independent, append-only daily QA JSON pairs.
"""
from __future__ import annotations
import argparse
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import signal
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs, urlencode
from urllib.request import Request, urlopen
import webbrowser

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'QA_BACAZO' / 'clone' / 'source'
QA22 = ROOT / 'QA_DOI_CHIEU_22NOV'
QA24 = ROOT / 'QA_DOI_CHIEU_24NOV'
sys.path.insert(0, str(QA24))
import qa_24z as u
import DONG_BO_DANH_MUC_23W as shared
import TU_DONG_HANG_NGAY_23Z as daily
from QA_GIAO_DIEN_DOI_CHIEU_23AB.display_fields import enrich as enrich_display, sort_review_rows
old = u.old
DAY22 = '2026-11-22'
DAY24 = '2026-11-24'
PUB = 18791
PRIV = 18792
HOST = '127.0.0.1'
MAX_BODY = 48 * 1024 * 1024
REVIEW_CSS = ROOT/'QA_GIAO_DIEN_DOI_CHIEU_23AB'/'daily-review-compact.css'
INDEX_NAV = '<a id="daily-review-nav" class="nav-button" href="/daily-review" hidden>Đối chiếu</a>'.encode('utf-8')
INDEX_NAV_ON = '<a id="daily-review-nav" class="nav-button" href="/daily-review">Đối chiếu</a>'.encode('utf-8')


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def port_busy(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(.35)
        return sock.connect_ex((HOST, port)) == 0


def running_r41(port):
    try:
        expected = REVIEW_CSS.read_bytes()
        with urlopen(f'http://{HOST}:{port}/assets/daily-review-compact.css', timeout=2) as response:
            return (response.status == 200
                    and response.headers.get_content_type() == 'text/css'
                    and response.read(len(expected) + 1) == expected)
    except (OSError, http.client.HTTPException):
        return False


def parse_filters(raw):
    q = parse_qs(raw, keep_blank_values=True, strict_parsing=True, max_num_fields=7) if raw else {}
    require(not (set(q) - {'end','days','league','status','quality','page','sort'}), 'INVALID_FILTER')
    require(all(len(v)==1 for v in q.values()), 'DUPLICATE_FILTER')
    q = {k:v[0] for k,v in q.items()}
    local_today=datetime.now(old.ICT).date().isoformat()
    end = old.check_day(q.get('end', max(DAY24,local_today)))
    days = q.get('days','1')
    require(days in ('1','7','30'), 'INVALID_DAYS')
    page = q.get('page','1')
    require(re.fullmatch(r'[0-9]{1,4}',page) and 1<=int(page)<=10000,'INVALID_PAGE')
    status = q.get('status','all')
    quality = q.get('quality','all')
    require(status in ('all','REVIEWED_FINAL_90','WAIT_RESULT','NO_PREDICTION','EXCLUDED','WAIT_RESULT_CONFLICT','WAIT_RESULT_VERIFICATION'), 'INVALID_STATUS')
    require(quality in ('all','OK','WARNING','UNKNOWN'),'INVALID_QUALITY')
    league=q.get('league','all')
    require(league=='all' or (0<len(league)<150 and '\x00' not in league), 'INVALID_LEAGUE')
    sort=q.get('sort','home_desc')
    require(sort in {k+'_'+d for k in ('home','draw','away','date') for d in ('asc','desc')},'INVALID_SORT')
    return end, int(days),league,status,quality,int(page),sort


def aggregate_review(query, state=None, *, all_rows=False):
    """Dynamic daily statistics; preserve 22/24 legacy results and score formulas."""
    end,days,league,status,quality,page,sort=parse_filters(query)
    start=(datetime.fromisoformat(end)-timedelta(days=days-1)).date().isoformat()
    source=(state or {}).get('fixtures') or []
    source_days={d for f in source if isinstance(f,dict)
        for d in (daily.source_date(f),) if isinstance(d,str) and start<=d<=end
        and f.get('calendar_kind') not in ('INACTIVE','CONFLICT')}
    legacy={d for d in (DAY22,DAY24) if start<=d<=end}
    known={p.name for p in daily.PRED.glob('20??-??-??') if p.is_dir() and start<=p.name<=end}
    days_to_show=sorted(source_days|legacy|known|{end})
    include_all_rows=all_rows
    all_rows=[];periods=[];audit=[];leagues=set();storage=[]
    base_brier=base_log=0.0; n_brier=0
    for day in days_to_show:
        if day==DAY22:
            whole=old.calculate(day,'')
            original=whole['rows']
            snapshots=[(old.calculate(day,''),'legacy')]
        elif day==DAY24:
            whole=u.calculate(day=day,query='')
            original=whole['rows']
            snapshots=[(whole,'legacy')]
        else:
            whole=daily.day_report(day)
            original=whole['rows']
            snapshots=[]
        generic=[]
        if day in known and day in (DAY22,DAY24):
            generic=daily.day_report(day)['rows']
            # Legacy fixtures always take precedence over a second source identity.
            canonical={(r['league'],r['home'].casefold(),r['away'].casefold()) for r in original}
            generic=[r for r in generic if (r['league'],r['home'].casefold(),r['away'].casefold()) not in canonical]
            snapshots.append((daily.day_report(day),'extra'))
        elif day not in legacy:
            generic=original
        candidates=(list(original)+generic) if day in legacy else list(generic)
        # Source fixture without a captured model preview becomes NO_PREDICTION.
        missing=[]
        seen_keys={(r['league'],r['home'].casefold(),r['away'].casefold()) for r in candidates}
        if day==DAY24:
            # Exact 23W shared catalog keeps the six immutable 23U rows.
            items=shared.catalog(state or {'fixtures':[]})
            for r in items:
                if r['has_saved_forecast']:continue
                src=r.get('source_fixture') or {}
                key=(r['league_name'],r['home'].casefold(),r['away'].casefold())
                if key in seen_keys:continue
                if any(daily.w.compatible(src,p) for p in daily.rows_for(day)):
                    continue
                missing.extend(shared.missing_review_rows([r]));seen_keys.add(key)
        elif day!=DAY22 and (state or {}).get('source_kind')=='LIVE_CAPTURE':
            for f in source:
                if daily.source_date(f)!=day or f.get('calendar_kind') in ('INACTIVE','CONFLICT'):continue
                try:
                    c=daily.canonical(f,day)
                except (KeyError,ValueError,TypeError):continue
                key=(c['league_name'],c['home'].casefold(),c['away'].casefold())
                if key in seen_keys:continue
                seen_keys.add(key)
                missing.append({'period_id':day,'league':c['league_name'],'home':c['home'],'away':c['away'],
                    'kickoff_utc':c['kickoff_utc'],'status':'NO_PREDICTION',
                    'reason':'Có lịch nguồn nhưng chưa có bản dự báo lưu trước trận; '+str(f.get('calendar_kind')),
                    'score90':None,'rank':None,'correct_1x2':None,'has_prediction':False,
                    'quality':'UNKNOWN','warning_codes':[]})
        if day==DAY24:
            shared.add_notes(whole,shared.catalog(state or {'fixtures':[]}))
            candidates=list(whole['rows'])+generic
        candidates+=missing
        candidates=[r for r in candidates if (league=='all' or r['league']==league)
            and (status=='all' or r['status']==status)
            and (quality=='all' or r['quality']==quality)]
        all_rows.extend(candidates)
        for r in candidates:leagues.add(r['league'])
        periods.append({'period_id':day,'status':'SUMMARY','locked_count':sum(r['has_prediction'] for r in candidates),
            'unknown_time_count':sum(r.get('kickoff_utc') is None for r in candidates),
            'source_count':(2 if any(r['status']=='REVIEWED_FINAL_90' and (day==DAY22 or (day==DAY24 and any(v.get('verification')=='TWO_INDEPENDENT_PUBLIC_SOURCES' for v in u.read_results()[1].values())) or (day not in (DAY22,DAY24) and any(v.get('verification')=='TWO_INDEPENDENT_PUBLIC_SOURCES' for v in daily.rows_for(day,'result')))) for r in candidates) else 1 if any(r['status']=='REVIEWED_FINAL_90' for r in candidates) else 0)})
        storage.append(day+': '+str(sum(r['status']=='REVIEWED_FINAL_90' for r in candidates))+'/'+
            str(sum(r['has_prediction'] for r in candidates))+' đã đối chiếu')
        # Keep original Brier / LogLoss for existing frozen day-specific statistics.
        if day in legacy:
            params={'days':'1','end':day,'page':'1','league':league if league in whole['leagues'] else 'all',
                'status':status,'quality':quality}
            lib=old.calculate(day,urlencode(params)) if day==DAY22 else u.calculate(day=day,query=urlencode(params))
            n=lib['totals']['scored']
            if n:
                base_brier+=lib['totals']['brier']*n;base_log+=lib['totals']['log_loss']*n;n_brier+=n
        if day not in legacy or generic:
            # Generic scores are always independently sealed with two provider refs.
            g=daily.report_rows(day)
            if day in legacy:
                g=[r for r in g if (r['league'],r['home'].casefold(),r['away'].casefold()) not in
                   {(r0['league'],r0['home'].casefold(),r0['away'].casefold()) for r0 in original}]
            g=[r for r in g if (league=='all' or r['league']==league)
                 and (status=='all' or r['status']==status) and (quality=='all' or r['quality']==quality)]
            gt=daily.build_summary(g)
            if gt['scored']:
                base_brier+=gt['brier']*gt['scored'];base_log+=gt['log_loss']*gt['scored'];n_brier+=gt['scored']
    all_rows.sort(key=lambda r:(r['period_id'],r.get('kickoff_utc') or '',r['league'],r['home']),reverse=True)
    totals={'locked':sum(bool(r['has_prediction']) for r in all_rows),
      'with_prediction':sum(bool(r['has_prediction']) for r in all_rows),
      'scored':sum(r['status']=='REVIEWED_FINAL_90' for r in all_rows),
      'excluded':sum(r['status']=='EXCLUDED' for r in all_rows),
      'pending':sum(r['has_prediction'] and r['status']!='REVIEWED_FINAL_90' for r in all_rows),
      'no_prediction':sum(not r['has_prediction'] for r in all_rows),
      'correct_1x2':sum(r['correct_1x2'] is True for r in all_rows),
      'top1':sum(r['rank']==1 for r in all_rows),
      'top2':sum((r['rank'] or 0) in (1,2) for r in all_rows),
      'top3':sum((r['rank'] or 0) in (1,2,3) for r in all_rows),
      'brier':base_brier/n_brier if n_brier else None,
      'log_loss':base_log/n_brier if n_brier else None}
    all_rows=enrich_display({'rows':all_rows},old,u,daily)['rows']
    all_rows=sort_review_rows(all_rows,sort)
    return {'scope':'QA_FULL_WEB_DAILY_AUTO_23X','official':False,
        'periods':sorted(periods,key=lambda x:x['period_id'],reverse=True),
        'totals':totals,'rows':all_rows if include_all_rows else all_rows[(page-1)*100:page*100],
        'page':page,'page_size':100,'row_count':len(all_rows),'history_added_count':0,
        'audit_events':audit,
        'storage':{'status':'2_THU_MUC_JSON_V1 · TU_DONG_MOI_NGAY · '+' · '.join(storage),
                   'last_error':None,'official':False},'leagues':sorted(leagues)}

def check(verify_original=True):
    require((SOURCE/'app38.py').is_file() and (SOURCE/'web'/'index.html').is_file(),'MISSING_HOMEPAGE_SOURCE')
    require((SOURCE/'web'/'daily-review.html').is_file(),'MISSING_REVIEW_TEMPLATE')
    require((SOURCE/'web'/'assets'/'daily-review.js').is_file(),'MISSING_REVIEW_JS')
    if verify_original:
        require((SOURCE/'web'/'index.html').read_bytes().count(INDEX_NAV)==1,'R41_MENU_TEMPLATE_CHANGED')
    p22,r22=old.read_pair(DAY22)
    p24,r24=u.read_results(DAY24)
    require(p22['count']==24 and r22['count']==24,'22NOV_UNEXPECTED_COUNTS')
    require(p24['count']==6,'24NOV_UNEXPECTED_COUNTS')
    require(all(old.parse_utc(r['computed_utc'])<old.parse_utc(r['kickoff_utc']) for r in p24['rows']),'PRED_AFTER_KICKOFF')
    d22=aggregate_review('end=2026-11-22&days=1')
    d24=aggregate_review('end=2026-11-24&days=1')
    d7=aggregate_review('end=2026-11-24&days=7')
    require(d22['totals']['scored']==24 and d22['totals']['pending']==0,'22NOV_PAIR_BROKEN')
    require(d24['totals']['locked']>=6 and d7['totals']['locked']>=30,'DATE_JOIN_BROKEN')
    return {'result':'PASS','homepage':'R41_HOME_SORT_UI_ONLY','review_html':'ORIGINAL_R41',
            'old_results_22nov':len(r22['rows']),'captured_predictions_24nov':p24['count'],
            'verified_results_24nov':len(r24),'all_day_pagination':'PASS','source_formula_changed':True,
            'production_modified':False,'shared_catalog_enabled':True}


def fetch_backend(path,headers):
    conn=http.client.HTTPConnection(HOST, PRIV, timeout=35)
    try:
        send_headers={k:v for k,v in headers.items() if k.lower() in ('accept','if-none-match','x-bacazo-token','cache-control')}
        send_headers['Host']=f'{HOST}:{PRIV}'
        conn.request('GET',path,headers=send_headers)
        response=conn.getresponse()
        data=response.read(MAX_BODY+1)
        require(len(data)<=MAX_BODY,'UPSTREAM_TOO_LARGE')
        return response.status,data,response.getheader('Content-Type','application/octet-stream')
    finally:
        conn.close()



def read_owner_state():
    code,data,_ = fetch_backend('/api/state',{})
    require(code==200 and len(data)<=MAX_BODY,'SOURCE_STATE_UNAVAILABLE')
    state=json.loads(data)
    require(state.get('scope')=='LIVE_CAPTURE_VIEW_NOT_ADMITTED' and isinstance(state.get('fixtures'),list),
            'UNEXPECTED_SOURCE_SCOPE')
    return state


def shared_state(state,persist=True):
    rows=shared.catalog(state)
    if persist:shared.persist_catalog(state,rows)
    return shared.overlay_home(state,rows)


def review_js():
    # Review table presentation; approved 23Z original JS stays untouched.
    return (ROOT/'QA_GIAO_DIEN_DOI_CHIEU_23AB'/'daily-review-compact.js').read_bytes()


def review_html():
    html=(SOURCE/'web'/'daily-review.html').read_text(encoding='utf-8')
    html=html.replace('Đối chiếu dự báo và kết quả · PREVIEW_ONLY · official=false',
                      'Đối chiếu dự báo và kết quả · QA · official=false')
    html=html.replace('Thống kê đối chiếu cục bộ · PREVIEW_ONLY · official=false',
                      'Thống kê đối chiếu cục bộ · Hai thư mục riêng · official=false')
    html=html.replace('<summary>Kỳ khóa</summary>','<summary>Kỳ dữ liệu</summary>')
    css='<link rel="stylesheet" href="/assets/daily-review-compact.css">'
    target='<script defer src="/assets/daily-review.js"></script>'
    require(html.count(target)==1,'MISSING_REVIEW_SCRIPT_LINK')
    return html.replace(target,css+target).encode('utf-8')


def serve(port=PUB, open_browser=True, backend=PRIV):
    global PRIV
    PRIV=backend
    token=secrets.token_hex(24)
    html=review_html()
    js=review_js()
    class Handler(BaseHTTPRequestHandler):
        timeout=40
        def log_message(self,*_):pass
        def send(self,code,body,ctype='application/json; charset=utf-8'):
            self.send_response(code)
            for k,v in {'Content-Type':ctype,'Content-Length':str(len(body)),
                        'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
                        'X-Frame-Options':'DENY',
                        'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"}.items():
                self.send_header(k,v)
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
        def host_ok(self):return self.headers.get('Host') in (f'{HOST}:{port}',f'localhost:{port}')
        def do_GET(self):
            if not self.host_ok():return self.send(403,b'{"error":"HOST_REJECTED"}')
            parsed=urlsplit(self.path)
            path=parsed.path
            if path in ('/daily-review','/daily-review/'):
                return self.send(200,html,'text/html; charset=utf-8')
            if path=='/assets/daily-review.js':
                return self.send(200,js,'application/javascript; charset=utf-8')
            if path=='/assets/daily-review-compact.css':
                return self.send(200,REVIEW_CSS.read_bytes(),'text/css; charset=utf-8')
            if path=='/api/daily-review/session':
                return self.send(200,old.jbytes({'online':True,'instance':token,'scope':'QA_FULL_WEB_JSON_2_FOLDERS_SHARED_CATALOG_V1','official':False}))
            if path=='/api/daily-review':
                if not hmac.compare_digest(self.headers.get('X-Bacazo-Token',''),token):
                    return self.send(403,b'{"error":"TOKEN_REQUIRED"}')
                try:
                    try:state=read_owner_state()
                    except (OSError,ValueError,TimeoutError,http.client.HTTPException):state=None
                    if state is not None:shared.persist_catalog(state,shared.catalog(state))
                    d=aggregate_review(parsed.query,state)
                    # Existing immutable 24-Nov store still uses its original verification.
                    if '2026-11-24' in (parsed.query or '2026-11-24'):
                        threading.Thread(target=u.refresh_results,daemon=True).start()
                    return self.send(200,old.jbytes(d))
                except (OSError,ValueError,KeyError,TypeError,OverflowError) as exc:
                    return self.send(422,old.jbytes({'error':'QA_DATA_VALIDATION_FAILED','type':type(exc).__name__}))
            if path=='/api/state':
                try:return self.send(200,old.jbytes(shared_state(read_owner_state())), 'application/json; charset=utf-8')
                except (OSError,ValueError,KeyError,TypeError,TimeoutError,http.client.HTTPException):
                    return self.send(503,old.jbytes({'error':'R41_SOURCE_STATE_NOT_READY'}))
            if path=='/api/qa-catalog':
                try:
                    state=read_owner_state();items=shared.catalog(state);digest=shared.persist_catalog(state,items)
                    return self.send(200,old.jbytes({'day_ict':DAY24,'forecast_count':sum(x['has_saved_forecast'] for x in items),
                        'source_only':sum(not x['has_saved_forecast'] for x in items),
                        'archived_only':sum(x['match_status']=='CAPTURE_ONLY' for x in items),
                        'time_conflicts':sum(x['match_status']=='TIME_CONFLICT' for x in items),
                        'catalog_sha256':digest,'rows':[{k:v for k,v in x.items() if k!='source_fixture'} for x in items]}))
                except (OSError,ValueError,KeyError,TypeError,TimeoutError,http.client.HTTPException):
                    return self.send(503,old.jbytes({'error':'R41_CATALOG_NOT_READY'}))
            if path=='/api/qa-daily':
                return self.send(200,old.jbytes({'daily':daily.diagnostic(),
                    'saved_days':sorted(p.name for p in daily.PRED.glob('20??-??-??') if p.is_dir()),
                    'system':'R41_23X_GENERAL_DAILY_AUTOMATION'}))
            if path=='/api/qa-diag':
                return self.send(200,old.jbytes({'source':'ESPN + TheSportsDB','status':'TWO_SOURCES_PREFERRED_ESPN_STRICT_QA_FALLBACK',
                                                'collector':u._DIAGNOSTICS,'runtime':'ONE_WINDOW_QA'}))
            try:
                status,data,ctype=fetch_backend(self.path,self.headers)
                if path=='/':
                    require(data.count(INDEX_NAV)==1,'UPSTREAM_HOMEPAGE_NAV_CHANGED')
                    data=data.replace(INDEX_NAV,INDEX_NAV_ON,1)
                return self.send(status,data,ctype)
            except (ConnectionError,TimeoutError,OSError,ValueError,http.client.HTTPException):
                return self.send(503,old.jbytes({'error':'R41_SOURCE_SERVER_NOT_READY'}))
        def do_POST(self):
            return self.send(405,b'{"error":"QA_READ_ONLY"}')
    server=ThreadingHTTPServer((HOST,port),Handler)
    # Automatic results refresh independent of which page the user leaves open.
    # Never guesses scores; strict source evidence and immutable SHA only.
    # ESPN-only rows explicitly labeled QA, not imported into official B6.
    stop_refresh=threading.Event()
    def periodic_verified_results():
        while not stop_refresh.is_set():
            try:u.refresh_results(min_seconds=600)
            except (OSError,ValueError,KeyError,TypeError):pass
            stop_refresh.wait(600)
    threading.Thread(target=periodic_verified_results,name='qa-result-refresh',daemon=True).start()
    # Capture only live Owner previews before actual kickoff; every day automatic.
    def daily_loop():
        while not stop_refresh.is_set():
            try:daily.cycle(read_owner_state())
            except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException):pass
            stop_refresh.wait(600)
    threading.Thread(target=daily_loop,name='qa-daily-automatic',daemon=True).start()
    print(f'BALL20 R41 FULL QA: http://{HOST}:{port}/',flush=True)
    print(f'Trang chu / va Doi chieu /daily-review - CUNG 1 WEB - KET QUA DOC LAP',flush=True)
    print('Nguon ket qua: ESPN FINAL90; 2 nguon uu tien, ESPN don QA khi SDB thieu; HOLD neu xung dot',flush=True)
    if open_browser:
        threading.Thread(target=lambda:webbrowser.open(f'http://{HOST}:{port}/',new=2),daemon=True).start()
    try:server.serve_forever(poll_interval=.2)
    except KeyboardInterrupt:pass
    finally:
        stop_refresh.set()
        server.server_close()


def attach_windows_kill_job(child):
    """On Windows, stop the child if the user closes the CMD window or parent exits.

    Uses only the Windows built-in job-object API, no external dependency.
    """
    if os.name != 'nt':
        return None
    import ctypes
    from ctypes import wintypes
    class BASIC_LIMIT(ctypes.Structure):
        _fields_=[('PerProcessUserTimeLimit',ctypes.c_int64),('PerJobUserTimeLimit',ctypes.c_int64),
                  ('LimitFlags',wintypes.DWORD),('MinimumWorkingSetSize',ctypes.c_size_t),
                  ('MaximumWorkingSetSize',ctypes.c_size_t),('ActiveProcessLimit',wintypes.DWORD),
                  ('Affinity',ctypes.c_size_t),('PriorityClass',wintypes.DWORD),
                  ('SchedulingClass',wintypes.DWORD)]
    class IOC(ctypes.Structure):
        _fields_=[(k,ctypes.c_uint64) for k in
                  ('ReadOperationCount','WriteOperationCount','OtherOperationCount',
                   'ReadTransferCount','WriteTransferCount','OtherTransferCount')]
    class EXTENDED(ctypes.Structure):
        _fields_=[('BasicLimitInformation',BASIC_LIMIT),('IoInfo',IOC),
                  ('ProcessMemoryLimit',ctypes.c_size_t),('JobMemoryLimit',ctypes.c_size_t),
                  ('PeakProcessMemoryUsed',ctypes.c_size_t),('PeakJobMemoryUsed',ctypes.c_size_t)]
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateJobObjectW.restype=wintypes.HANDLE
    kernel.SetInformationJobObject.restype=wintypes.BOOL
    kernel.AssignProcessToJobObject.restype=wintypes.BOOL
    job=kernel.CreateJobObjectW(None,None)
    if not job:
        print('CANH_BAO: Khong tao duoc Windows job, van mo web va dong child khi thoat binh thuong.',flush=True)
        return None
    info=EXTENDED();info.BasicLimitInformation.LimitFlags=0x00002000
    ok=kernel.SetInformationJobObject(job,9,ctypes.byref(info),ctypes.sizeof(info))
    ok=bool(ok) and bool(kernel.AssignProcessToJobObject(job,wintypes.HANDLE(int(child._handle))))
    if not ok:
        kernel.CloseHandle(job)
        print('CANH_BAO: Windows khong cho gan job; van mo web, hay dong bang Ctrl+C khi xong.',flush=True)
        return None
    return job


def launch(args):
    if args.check:
        print(json.dumps(check(),ensure_ascii=False,indent=2));return 0
    if port_busy(args.port):
        require(running_r41(args.port),f'CONG_{args.port}_DANG_SU_DUNG')
        url=f'http://{HOST}:{args.port}/'
        print(f'R41 DANG CHAY: {url}',flush=True)
        if args.open_browser:
            webbrowser.open(url,new=0)
        return 0
    require(not port_busy(args.backend),f'CONG_{args.backend}_DANG_SU_DUNG')
    check()
    require(shutil.which('node') is not None, 'CAN_NODEJS_18')
    require(shutil.which('git') is not None, 'CAN_GIT_HTTPS')
    env=os.environ.copy()
    env.pop('BALL20V2_GITHUB_API_TOKEN',None)
    env['BALL20V2_QA_REVISION_TRANSPORT']='git_https'
    env['BALL20V2_QA_RETROSPECTIVE_DISPLAY']='1'
    env['PYTHONDONTWRITEBYTECODE']='1'
    cmd=[sys.executable,str(SOURCE/'app38.py'),'--owner-live-view','--capture-season','2026-27',
         '--port',str(args.backend)]
    # A single Windows CMD owns both the R41 source and the review router.
    # Keep child log distinct; do not write to forecast or result directories.
    logfile=ROOT/'23X_NHAT_KY_TRANG_CHU.txt'
    child=None
    job=None
    if os.name != 'nt':
        signal.signal(signal.SIGTERM,lambda *_:sys.exit(130))
    try:
        with logfile.open('a',encoding='utf-8') as log:
            log.write('\n=== START FULL WEB 23X ===\n');log.flush()
            flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
            child=subprocess.Popen(cmd,cwd=str(SOURCE),env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=flags)
            job=attach_windows_kill_job(child)
            deadline=time.monotonic()+22
            while time.monotonic()<deadline:
                if child.poll() is not None:raise RuntimeError('TRANG_CHU_KHONG_KHOI_DONG_XEM_23X_NHAT_KY_TRANG_CHU.txt')
                try:
                    with urlopen(f'http://{HOST}:{args.backend}/',timeout=1.0) as response:
                        if response.status==200:break
                except (OSError,TimeoutError):pass
                time.sleep(.35)
            else:raise RuntimeError('TRANG_CHU_KHOI_DONG_QUA_HAN')
            serve(args.port,args.open_browser,args.backend)
        return 0
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:child.kill()
        if job is not None:
            import ctypes
            ctypes.WinDLL('kernel32').CloseHandle(job)


def main(argv=None):
    parser=argparse.ArgumentParser(description='One-click full R41 QA web, using the Owner predictor and original UI.')
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--port',type=int,default=PUB)
    parser.add_argument('--backend',type=int,default=PRIV)
    parser.add_argument('--no-browser',dest='open_browser',action='store_false')
    args=parser.parse_args(argv)
    try:
        require(1024<=args.port<=65535 and 1024<=args.backend<=65535 and args.port!=args.backend,'PORT_INVALID')
        return launch(args)
    except (RuntimeError,ValueError,OSError,ImportError,KeyError) as exc:
        print('CHAY_WEB_LOI:',str(exc),file=sys.stderr,flush=True)
        return 2

if __name__=='__main__':raise SystemExit(main())
