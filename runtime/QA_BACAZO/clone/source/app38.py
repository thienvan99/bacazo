"""One local candidate. Synthetic runtime requires separate approval; never live."""
import argparse,json,secrets,shutil,subprocess,re,base64,time,sys
from datetime import datetime,timezone
from pathlib import Path
from http.server import HTTPServer,ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlsplit,parse_qs
BUILD="BACAZO V1 · 3.1–3.4 DELTA7_4 · 3.8 CANDIDATE"
OWNER_BUILD="BACAZO V1 · OWNER LIVE AUTO · PORT 8778"
OWNER_AUTO_PORT=8778
from offline_store import ROOT,MAX_BYTES,check_pins
from offline_integrated import Store,DB
from candidate.transport_plan import plan
from automatic_update37 import status as automatic_update_status
from preview38 import Preview38 as Preview
from preview_archive import Archive
from schedule_history import ScheduleHistory

def main():
    p=argparse.ArgumentParser(description='BACAZO isolated synthetic candidate, NOT authorized by this launcher')
    p.add_argument('--archive-preview',type=Path,help='Opt-in local folder for derived preview history; never official');p.add_argument('--preview-interval',type=int,default=3600,help='Preview refresh interval in seconds (minimum 300)');p.add_argument('--preview',action='store_true',help='Owner-authorized online preview; optional derived history');p.add_argument('--synthetic-root',type=Path);p.add_argument('--create',action='store_true');p.add_argument('--port',type=int,default=8765)
    p.add_argument('--offline-only',action='store_true',help='No online fetch permitted in this session');p.add_argument('--enable-preview-reports',action='store_true',help='Only in separately approved local preview scope');p.add_argument('--kickoff-file',type=Path,help='Opt-in rights-approved local kickoff metadata JSON; no network access to secondary sources')
    p.add_argument('--result-evidence',type=Path,help='Optional separately approved local FINAL_90 evidence; preview only')
    p.add_argument('--capture-view',action='store_true',help='Separate read-only capture scope; requires capture authorization, no store');p.add_argument('--capture-season',default='2026-27')
    p.add_argument('--owner-live-view',action='store_true',help='Owner-authorized automatic source view; no official DB');p.add_argument('--sportstatsapi-primary-schedule',action='store_true',help='Opt-in R4 SportStatsAPI primary schedule; requires Windows root authority, exact 18-league mapping and QA')
    p.add_argument('--daily-review-root',type=Path,help='Explicit isolated B6.2 local statistics folder; Owner Live only')
    p.add_argument('--enable-synthetic-reports',action='store_true',help='TEST_ONLY daily reports; never sends Telegram')
    p.add_argument('--open-browser',action='store_true',help='Open the local Owner Live page after successful bind')
    # Direct launch without arguments is the current Owner Live product. Explicit
    # synthetic/preview arguments still select their isolated legacy modes.
    args=p.parse_args(None if len(sys.argv)>1 else ['--owner-live-view','--port',str(OWNER_AUTO_PORT),'--open-browser']); check_pins()
    if args.open_browser and not args.owner_live_view:p.error('--open-browser is for Owner Live only')
    if args.daily_review_root is not None and not args.owner_live_view:p.error('--daily-review-root requires Owner Live')
    if args.sportstatsapi_primary_schedule and not args.owner_live_view:p.error('--sportstatsapi-primary-schedule requires --owner-live-view')
    if args.owner_live_view:args.capture_view=True
    if args.capture_view and (args.preview or args.synthetic_root or args.create or args.offline_only or args.enable_synthetic_reports or args.enable_preview_reports or args.archive_preview is not None or args.kickoff_file is not None or args.result_evidence is not None):p.error('capture view must not open any other scope/store')
    if args.enable_synthetic_reports and args.preview:p.error('synthetic reports cannot open preview')
    if args.enable_preview_reports and (not args.preview or args.archive_preview is None):p.error('reports require preview archive')
    if args.result_evidence is not None and (not args.preview or args.archive_preview is None): p.error('result evidence requires preview with archive')
    if not 1024<=args.port<=65535: p.error('port must be 1024–65535')
    node=shutil.which('node')
    if node is None:p.error('Node.js 18+ must be installed and on PATH')
    try:
        version=subprocess.run([node,'--version'],capture_output=True,text=True,timeout=5,check=True).stdout.strip()
        if not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+',version) or int(version[1:].split('.')[0])<18:p.error('Node.js 18+ is required')
    except (OSError,subprocess.SubprocessError):p.error('Cannot run Node.js')
    if args.capture_view:
        from capture_view37 import CaptureView
        try:
            if args.owner_live_view:
                from candidate.capture_authority_v3 import enable_owner_view
                from owner_live_view import OwnerLiveView
                enable_owner_view()
                review=None
                if args.daily_review_root is not None:
                    from daily_review_cycle import DailyReviewCycleStore
                    try:review=DailyReviewCycleStore(args.daily_review_root)
                    except (OSError,ValueError,PermissionError):p.error('B6.2 storage unavailable or not authorized')
                if args.sportstatsapi_primary_schedule:
                    from candidate.sportstatsapi_schedule_runtime import build_scheduler
                    from candidate.sportstatsapi_schedule import LEAGUE_CODES
                    s=OwnerLiveView(args.capture_season,daily_review=review,
                                    capture_scheduler=build_scheduler(),
                                    expected_leagues=LEAGUE_CODES)
                else:
                    s=OwnerLiveView(args.capture_season,daily_review=review)
            else:s=CaptureView(args.capture_season)
        except ValueError:p.error('invalid capture season')
    elif args.preview:
        if args.synthetic_root or args.create: p.error('preview must not open synthetic or official ledger')
        if args.preview_interval<300: p.error('preview interval minimum 300 seconds')
        archive=None
        if args.archive_preview is not None:
            path=args.archive_preview.absolute()/'PREVIEW_HISTORY.sqlite'
            archive=Archive(path,create=not path.exists())
        s=Preview(offline_only=True,enable_reports=args.enable_preview_reports,result_evidence=args.result_evidence,interval=args.preview_interval,archive=archive,kickoff_file=args.kickoff_file,schedule_history=ScheduleHistory(args.archive_preview.absolute()/'KICKOFF_HISTORY.sqlite') if args.archive_preview is not None else None)
    else:
        if args.archive_preview is not None or args.kickoff_file is not None: p.error('archive/kickoff file requires --preview')
        if args.synthetic_root is None: p.error('--synthetic-root required unless --preview')
        root=args.synthetic_root.resolve(strict=True)
        if not root.is_dir() or not root.name.startswith('bacazo_synthetic_'): p.error('isolated synthetic root required')
        if args.create and any(root.iterdir()): p.error('new empty directory required')
        s=Store(root,create=args.create)
    report_error=None
    if not args.preview and not args.capture_view:
        import integrated_reporting35 as r35
    class LocalServer(HTTPServer):
        # Same main thread as Store and handlers. No SQLite connection crosses threads.
        last_tick=None
        def service_actions(self):
            nonlocal report_error
            if not args.enable_synthetic_reports:return
            now=time.monotonic()
            if self.last_tick is not None and now-self.last_tick<10:return
            self.last_tick=now
            try:
                r35.tick(s,datetime.now(timezone.utc));report_error=None
            except Exception:
                # Do not clear a pending marker or expose secret/raw exception data.
                report_error='REPORT_TICK_FAILED_VERIFY_STORE_BEFORE_RETRY'
    token=secrets.token_urlsafe(32)
    host=f'127.0.0.1:{args.port}'; origin='http://'+host
    files={'/':('index.html','text/html; charset=utf-8'),'/assets/styles.css':('assets/styles.css','text/css; charset=utf-8'),'/assets/app.js':('assets/app.js','application/javascript; charset=utf-8'),'/assets/evaluation34.js':('assets/evaluation34.js','application/javascript; charset=utf-8'),'/assets/reporting35.js':('assets/reporting35.js','application/javascript; charset=utf-8')}
    if args.owner_live_view:
        if args.daily_review_root is not None:
            files.update({'/daily-review':('daily-review.html','text/html; charset=utf-8'),'/assets/daily-review.js':('assets/daily-review.js','application/javascript; charset=utf-8')})
        else:
            # Keep the route human-readable when Owner Live was launched without
            # the explicit B6.1/B6.2 store root. Never expose the JSON capture
            # fallback as a browser page.
            files.update({'/daily-review':('daily-review-setup.html','text/html; charset=utf-8')})
    class Handler(BaseHTTPRequestHandler):
        timeout=15
        def reply(self,status,b,ctype='application/json; charset=utf-8'):
            self.send_response(status); self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(b))); self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'");
            try:self.end_headers(); self.wfile.write(b)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
        def data(self,status,obj):self.reply(status,json.dumps(obj,ensure_ascii=False,allow_nan=False).encode())
        def host_ok(self): return self.headers.get('Host')==host
        def do_GET(self):
            if not self.host_ok():return self.data(403,{'error':'host rejected'})
            route_path=urlsplit(self.path).path
            if route_path!='/':route_path=route_path.rstrip('/')
            if route_path in files:
                f,ct=files[route_path];raw=(ROOT/'web'/f).read_bytes()
                if route_path=='/assets/app.js' and args.preview:
                    old="else e('p','Chưa tích hợp phần lưu trữ, chấm điểm, báo cáo chính thức trong chế độ xem trước.',target,'panel pad-panel');return;}"
                    new="else if(['ket-qua','danh-gia'].includes(route)){window.bacazoEvaluation34(target,route);if(route==='danh-gia')window.bacazoReporting35(target,true);}else if(route==='bao-cao')window.bacazoReporting35(target,false);"+old
                    if raw.count(old.encode())!=1:return self.data(409,{'error':'3.4 UI binding mismatch'})
                    raw=raw.replace(old.encode(),new.encode())
                if route_path=='/' and args.owner_live_view:
                    raw=raw.replace('BACAZO V1 | Ứng viên ngoại tuyến'.encode(),'BACAZO V1 | Owner Live & Lịch sử'.encode())
                    raw=raw.replace('PC · TEST_ONLY'.encode(),b'PC | SOURCE').replace('Chờ quyền cập nhật tự động'.encode(),'AUTO · Đang khởi động'.encode()).replace('BACAZO V1 · ỨNG VIÊN THỬ NGHIỆM'.encode(),'BACAZO V1 · DỮ LIỆU NGUỒN'.encode()).replace('Chỉ dữ liệu giả TEST_ · Dữ liệu thật chưa được nhập'.encode(),'Đang kết nối nguồn; không ghi kho chính thức'.encode())
                if route_path=='/' and args.owner_live_view and args.daily_review_root is not None:
                    nav_hidden='<a id="daily-review-nav" class="nav-button" href="/daily-review" hidden>Đối chiếu</a>'.encode()
                    nav_visible='<a id="daily-review-nav" class="nav-button" href="/daily-review">Đối chiếu</a>'.encode()
                    if raw.count(nav_hidden)!=1:return self.data(409,{'error':'DAILY_REVIEW_NAV_TEMPLATE_MISMATCH'})
                    raw=raw.replace(nav_hidden,nav_visible,1)
                if route_path=='/' and args.preview:raw=raw.replace(b'<script src="assets/app.js" defer></script>',b'<script src="assets/evaluation34.js" defer></script><script src="assets/reporting35.js" defer></script><script src="assets/app.js" defer></script>')
                return self.reply(200,raw,ct)
            try:
                if args.capture_view:
                    if self.path=='/api/state':return self.data(200,dict(s.projection(),instance=token,build=OWNER_BUILD if args.owner_live_view else BUILD))
                    if args.owner_live_view and args.daily_review_root is None and urlsplit(self.path).path in ('/api/daily-review/session','/api/daily-review'):
                        return self.data(503,{'error':'B63_DAILY_REVIEW_ROOT_NOT_CONFIGURED','message':'Owner Live đang chạy nhưng chưa được gắn kho DAILY REVIEW. Cấu hình DAILY_REVIEW_ROOT.txt rồi khởi động lại bằng --daily-review-root.'})
                    if self.path=='/api/daily-review/session' and args.owner_live_view and args.daily_review_root is not None:
                        if not s._authorized():return self.data(403,{'error':'WAIT_AUTHORIZATION'})
                        return self.data(200,{'instance':token,'online':True})
                    if urlsplit(self.path).path=='/api/daily-review' and args.owner_live_view and args.daily_review_root is not None:
                        if self.headers.get('X-Bacazo-Token')!=token or not s._authorized():return self.data(403,{'error':'WAIT_AUTHORIZATION'})
                        from daily_review_read import read_review
                        try:
                            result=read_review(review,urlsplit(self.path).query,datetime.now(timezone.utc))
                            if not s._authorized():return self.data(403,{'error':'WAIT_AUTHORIZATION'})
                            return self.data(200,result)
                        except PermissionError:return self.data(403,{'error':'WAIT_AUTHORIZATION'})
                        except (ValueError,OverflowError):return self.data(400,{'error':'B63_REVIEW_QUERY_OR_DATA_INVALID'})
                        except Exception:return self.data(409,{'error':'B63_REVIEW_UNAVAILABLE'})
                    return self.data(404,{'error':'capture view is read-only and separate'})
                if self.path=='/api/history-catalog' and not args.preview:
                    # Metadata-only projection. No raw source/config/path, no database mutation.
                    return self.data(200,json.loads((ROOT/'history_catalog_metadata.json').read_text(encoding='utf-8')))
                if urlsplit(self.path).path=='/api/preview-archive' and args.preview and s.archive is not None:
                    params=parse_qs(urlsplit(self.path).query,strict_parsing=True)
                    if set(params)-{'before'} or any(len(v)!=1 or not v[0].isascii() or not v[0].isdigit() or len(v[0])>18 for v in params.values()):raise ValueError('invalid archive cursor')
                    return self.data(200,s.archive.projection(limit=200,before=int(params['before'][0]) if 'before' in params else None))
                if self.path=='/api/schedule-history' and args.preview and s.schedule_history is not None:return self.data(200,s.schedule_history.projection())
                if self.path=='/api/evaluation34' and args.preview:
                    if s.evaluation is None:return self.data(409,{'error':'Cần bật kho lịch sử xem trước để đối chiếu'})
                    return self.data(200,s.evaluation.report(s.clock()))
                if self.path=='/api/reporting35' and args.preview:
                    if s.reports is None:return self.data(200,{'scope':'PREVIEW_REPORT_NOT_ADMITTED','reports':[],'telegram':'DISABLED','monitor':None,'error':'Báo cáo chưa được cấp quyền ghi trong phiên này'})
                    return self.data(200,s.reports.projection())
                if self.path=='/api/preview-status' and args.preview:return self.data(200,dict(s.status(),instance=token))
                if self.path=='/api/state':
                    p=s.projection()
                    if not args.preview:
                        r=r35.projection(s)
                        if r['checkpoint']!=list(p['checkpoint']):raise ValueError('report projection head changed')
                        enabled=args.enable_synthetic_reports and p['recovery_status']=='READY' and not (p['parent_checkpoint'] or {}).get('historical')
                        r.update(scheduler='TEST_ONLY_ON' if enabled else 'OFF',error=report_error)
                        p['reports']=r['reports'];p['reporting35']=r
                    return self.data(200,dict(p,csrf=token,instance=token,build=BUILD,automatic_update=automatic_update_status()))
                if not args.preview and urlsplit(self.path).path=='/api/reporting35/saved':
                    params=parse_qs(urlsplit(self.path).query,strict_parsing=True)
                    if set(params)!={'revision'} or len(params['revision'])!=1:raise ValueError('report revision required')
                    s.projection() # verify marker, scope and current anchor before historical read
                    return self.data(200,r35.saved(s,params['revision'][0]))
                return self.data(404,{'error':'not found'})
            except Exception as e: return self.data(409,{'error':str(e)})
        def do_POST(self):
            if not self.host_ok() or self.headers.get('Origin')!=origin or self.headers.get('X-Bacazo-Token')!=token:return self.data(403,{'error':'local origin/token required'})
            if args.capture_view:return self.data(403,{'error':'capture view is read-only'})
            if self.path not in ('/api/import','/api/outcomes','/api/outcome-preflight','/api/online-plan','/api/backup','/api/preview-toggle','/api/preview-refresh','/api/preview-backup'):return self.data(404,{'error':'not found'})
            # The current entrypoint has no user control to start network activity.
            # Reject before reading the request body in either scope.
            if self.path in ('/api/preview-toggle','/api/preview-refresh'):
                return self.data(403,{'error':'WAIT_AUTHORIZATION: automatic updates not enabled','automatic_update':automatic_update_status()})
            # Preview has no permission to receive synthetic business files. Reject
            # this scope before reading a body, not after inspecting its contents.
            if args.preview and self.path in ('/api/import','/api/outcomes','/api/outcome-preflight'):return self.data(403,{'error':'synthetic only'})
            before=None
            try:
                lengths=self.headers.get_all('Content-Length') or []
                if len(lengths)!=1 or not lengths[0].isascii() or not lengths[0].isdigit(): raise ValueError('invalid Content-Length')
                n=int(lengths[0]);limit=MAX_BYTES if self.path in ('/api/import','/api/outcomes') else 262144 if self.path=='/api/outcome-preflight' else 16384
                if self.headers.get('Transfer-Encoding') or not 0<n<=limit: raise ValueError('body limit')
                if not args.preview and self.path in ('/api/import','/api/outcomes','/api/outcome-preflight'):
                    before=s.projection()['checkpoint']
                if self.path=='/api/outcomes':
                    if args.preview:return self.data(403,{'error':'synthetic only'})
                    receipt=self.headers.get('X-Outcome-Receipt');s.verify_receipt(receipt,n)
                # Fence before bytes are consumed; crash/short body leaves durable HOLD.
                if not args.preview and self.path in ('/api/import','/api/outcomes','/api/outcome-preflight'):
                    with s.input_guard():
                        result=None
                        if self.path=='/api/outcomes':
                            try:s.verify_receipt(receipt,n,claim=True)
                            except ValueError as exc:result=dict(added=0,rejected=True,reason=str(exc))
                        if result is None:
                            raw=self.rfile.read(n)
                            if len(raw)!=n:raise ValueError('incomplete body')
                            if self.path=='/api/import':
                                evidence=None;input_raw=None
                                if self.headers.get('X-Import-Envelope')=='KICKOFF_V1':
                                    from offline_integrated import decode
                                    input_raw=raw;envelope=decode(raw)
                                    if type(envelope) is not dict or set(envelope)!={'schedule_base64','kickoff_base64'}:raise ValueError('import envelope schema')
                                    evidence=base64.b64decode(envelope['kickoff_base64'],validate=True);raw=base64.b64decode(envelope['schedule_base64'],validate=True)
                                result=s.ingest(raw,season=self.headers.get('X-Season'),league=self.headers.get('X-League'),reference_day=self.headers.get('X-Reference-Day'),kickoff_evidence=evidence,_guarded=True,_input_raw=input_raw)
                            elif self.path=='/api/outcomes':result=s.ingest_outcomes(raw,receipt=receipt,_guarded=True)
                            else:result=s.preflight_input(raw,_guarded=True)
                    projection=s.projection();after=projection['checkpoint'];return self.data(400 if result.get('rejected') else 200,dict(result,error=result.get('reason'),message=result.get('reason'),error_code='ADMISSION_REJECTED' if result.get('rejected') else None,accepted=not result.get('rejected'),state_changed=before!=after,checkpoint_before=before,checkpoint_after=after,store_id=projection['store_id'],epoch=projection['epoch'],instance=token,recovery_status=projection['recovery_status']))
                raw=self.rfile.read(n)
                if len(raw)!=n:raise ValueError('incomplete body')
                if args.preview:
                    if self.path=='/api/preview-backup' and s.archive is not None:return self.data(200,s.archive.backup())
                    return self.data(403,{'error':'preview does not import or use official store'})
                if self.path in ('/api/preview-toggle','/api/preview-refresh','/api/preview-backup'):return self.data(403,{'error':'preview mode required'})
                d=json.loads(raw)
                if self.path=='/api/backup': return self.data(200,s.backup(d['filename']))
                q=plan(d['season'],d['league'],d['revision']);return self.data(200,{'url':q.url,'online':False,'network_request':False,'status':'HOLD'})
            except Exception as e:
                after=None;recovery='UNKNOWN';identity={}
                if not args.preview:
                    try:projection=s.projection();after=projection['checkpoint'];recovery=projection['recovery_status'];identity={k:projection[k] for k in ('store_id','epoch')};identity['instance']=token
                    except Exception:recovery='RECOVERY_REQUIRED'
                return self.data(400,{'error':str(e),'message':str(e),'error_code':'COMMIT_STATUS_UNKNOWN' if recovery=='RECOVERY_REQUIRED' else 'REQUEST_FAILED','accepted':None if recovery=='RECOVERY_REQUIRED' else False,'rejected':None if recovery=='RECOVERY_REQUIRED' else True,'state_changed':None if before is None or after is None else before!=after,'checkpoint_before':before,'checkpoint_after':after,'recovery_status':recovery,**identity})
    http=None
    try:
        try:
            http=(ThreadingHTTPServer if args.preview else LocalServer)(('127.0.0.1',args.port),Handler)
        except OSError as exc:
            print('Cannot bind '+origin+'; close the other process using this port and retry. Browser was not opened. '+str(exc),file=sys.stderr,flush=True)
            raise SystemExit(1) from None
        if args.capture_view:s.start()
        print((OWNER_BUILD if args.owner_live_view else BUILD)+' | '+origin+((' | OWNER SOURCE VIEW | B6.2 LOCAL REVIEW' if args.daily_review_root is not None else ' | OWNER SOURCE VIEW | READ ONLY') if args.owner_live_view else ' | CAPTURE VIEW | RIGHTS CHECKED BEFORE NETWORK' if args.capture_view else ' | PREVIEW | ONLINE OFF' if args.preview else ' | SYNTHETIC ONLY | ONLINE OFF'),flush=True)
        if args.open_browser:
            import threading,webbrowser
            def open_local_page():
                try:webbrowser.open(origin+'/',new=2)
                except Exception:pass # URL is already printed; manual fallback.
            threading.Thread(target=open_local_page,name='bacazo-open-browser',daemon=True).start()
        http.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if http is not None: http.server_close()
        s.close()
if __name__=='__main__':main()
