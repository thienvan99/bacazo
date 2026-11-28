"""Owner-authorized C1 online preview; optional derived local archive, never admission."""
import http.client, ssl, json, re, subprocess, shutil, time, threading, copy
from datetime import datetime, timezone, timedelta
from pathlib import Path
from offline_store import ROOT, check_pins
from prepare_m0b import prepare_snapshot, CUTOFF
from vendor.openfootball_adapter import parse_snapshot,unique_object,bad_constant
from candidate.transport_plan import plan, validate_response
from kickoff_time import resolve as resolve_time, explicit, load_evidence, utc_str

LEAGUES=('en','es','de','it','fr')
ICT=timezone(timedelta(hours=7))
SCOPE='ONLINE_PREVIEW_NOT_ADMITTED'

def get_https(host,path,limit,timeout=10):
    if host not in ('api.github.com','raw.githubusercontent.com') or not path.startswith('/') or '\n' in path or '\r' in path:
        raise ValueError('source not allowed')
    deadline=time.monotonic()+timeout
    c=http.client.HTTPSConnection(host,timeout=timeout,context=ssl.create_default_context());r=None
    try:
        c.request('GET',path,headers={'User-Agent':'BACAZO-V1-preview','Accept':'application/json, text/plain','Accept-Encoding':'identity','Connection':'close'})
        sock=c.sock # HTTPConnection may detach it after reading Connection: close headers
        r=c.getresponse()
        if r.status!=200: raise ValueError(f'HTTP {r.status}; no redirect/retry')
        if r.getheader('Content-Encoding','identity').lower()!='identity': raise ValueError('encoding')
        length=r.getheader('Content-Length')
        if length is not None and (not length.isdigit() or int(length)>limit): raise ValueError('body size')
        chunks=[]; total=0
        while True:
            if r.isclosed() or (length is not None and total==int(length)):break
            remaining=deadline-time.monotonic()
            if remaining<=0: raise TimeoutError('deadline')
            if sock is not None: sock.settimeout(remaining)
            chunk=r.read1(min(65536,limit+1-total))
            if not chunk: break
            total+=len(chunk)
            if total>limit: raise ValueError('body limit')
            chunks.append(chunk)
        if length is not None and total!=int(length): raise ValueError('incomplete body')
        if time.monotonic()>deadline: raise TimeoutError('deadline')
        return b''.join(chunks),r.getheader('Content-Type','')
    finally:
        try:
            if r is not None:r.close()
        finally:c.close()

def revision(fetch):
    raw,ct=fetch('api.github.com','/repos/openfootball/football.json/commits/master',2*1024*1024)
    if ct.split(';')[0].strip().lower()!='application/json': raise ValueError('revision response type')
    doc=json.loads(raw,object_pairs_hook=unique_object,parse_constant=bad_constant)
    rev=doc['sha']
    if not isinstance(rev,str) or not re.fullmatch('[a-f0-9]{40}',rev): raise ValueError('invalid revision')
    return rev

def calculate(requests):
    check_pins()
    if not requests: return []
    node=shutil.which('node')
    if not node: raise ValueError('Node.js 18+ required')
    r=subprocess.run([node,str(ROOT/'calculate_preview.js')],input=json.dumps(requests,ensure_ascii=False).encode(),capture_output=True,timeout=30,check=True,cwd=ROOT)
    out=json.loads(r.stdout)
    if not isinstance(out,list) or len(out)!=len(requests): raise ValueError('engine response length')
    for x,y in zip(requests,out):
        p=y['p_nano']
        unknown=y.get('unknown_teams'); teams=(x['input']['home'],x['input']['away'])
        if not isinstance(unknown,list) or any(t not in teams for t in unknown) or len(set(unknown))!=len(unknown): raise ValueError('invalid engine fallback')
        if y['candidate_key']!=x['candidate_key'] or len(p)!=3 or any(type(i) is not int or not 0<=i<=10**9 for i in p) or sum(p)!=10**9: raise ValueError('engine response invalid')
    return out

# Time metadata is not an official kickoff. Never guess a timezone for HH:MM.
def kickoff(f):
    if 'kickoff_utc' in f:
        t=f['kickoff_utc']
        return explicit(t[:10],t[11:]) if isinstance(t,str) and len(t)>11 and t[10]=='T' else None
    return explicit(f['date'],f.get('source_time_raw'))

def eligible(f,now):
    if f.get('time_status')=='CONFLICT' or f.get('calendar_kind')=='CONFLICT':return 'pending'
    if f.get('source_provider')=='sportstatsapi':
        state=f.get('schedule_state')
        if state=='FINISHED' or state=='LIVE':return 'elapsed'
        if state!='SCHEDULED':return 'pending'
        k=kickoff(f)
        if k is None:return 'pending'
        return 'upcoming' if k>now else 'elapsed'
    if f.get('calendar_kind')=='INACTIVE':return 'pending'
    k=kickoff(f)
    if k is not None: return 'upcoming' if k>now else 'elapsed'
    d=now.astimezone(ICT).date().isoformat()
    prior=(now.astimezone(ICT).date()-timedelta(days=1)).isoformat()
    return 'upcoming' if f['date']>d else 'pending' if f['date']>=prior else 'elapsed'

def prepare_preview(raw,season,league,now,*,blocked=None,evidence=None,schedule_rows=None):
    return prepare_preview_snapshot(parse_snapshot(raw,season=season,league=league),season,now,blocked=blocked,evidence=evidence,schedule_rows=schedule_rows)

def prepare_preview_snapshot(snap,season,now,*,blocked=None,evidence=None,schedule_rows=None):
    # Shared staging path: same validations, dates and eligibility as raw preview.
    if blocked is not None:
        # A later removal of a published score must not resurrect a forecast in this session.
        blocked.update(o['candidate_key'] for o in snap['outcome_observations'] if o['source_score'] is not None)
    d=now.astimezone(ICT).date().isoformat()
    # The baseline validator requires a strictly later date. Use a screening
    # boundary two days earlier, then replace it with the real reference day.
    # Current/previous-day requests are gated by an explicit future offset.
    screening=max(CUTOFF,(now.astimezone(ICT).date()-timedelta(days=2)).isoformat())
    prepared=prepare_snapshot(snap,reference_day=screening)
    by={f['candidate_key']:f for f in snap['fixture_candidates']}
    times={key:resolve_time(f,evidence) for key,f in by.items()}
    if schedule_rows is not None:
        for obs in snap['outcome_observations']:
            f=by[obs['candidate_key']]
            # Observe schedule changes, never persist score or outcome fields.
            if obs['source_score'] is not None:continue
            schedule_rows.append(dict(f,fixture_id=f['candidate_key'],**times[f['candidate_key']],schedule_status=obs['source_status_raw'] or 'unspecified'))
    requests=[]; pending=[]; fixtures=[]
    if d<CUTOFF: return requests,fixtures,pending
    for req in prepared['requests']:
        f=dict(by[req['candidate_key']],**times[req['candidate_key']]); state=eligible(f,now)
        if blocked is not None and req['candidate_key'] in blocked: continue
        view=dict(req['input'],fixture_id=req['candidate_key'],season=season,source_ref=req['source_ref'],source_time_raw=f['source_time_raw'],**times[req['candidate_key']])
        if state=='pending': pending.append(view);continue
        if state!='upcoming': continue
        req['reference_day']=d
        requests.append(req);fixtures.append(view)
    return requests,fixtures,pending

class Preview:
    """Single background worker; optional separate preview archive. OFF invalidates in-flight work."""
    def __init__(self,fetch=get_https,*,interval=3600,retry=300,clock=None,archive=None,kickoff_file=None,schedule_history=None):
        self.kickoff_file=kickoff_file;self.schedule_history=schedule_history;self.schedule_error=None;self.schedule_added=None;self.fetch=fetch;self.interval=interval;self.retry=retry;self.archive=archive;self.archive_error=None;self.archive_last=None
        self.clock=clock or (lambda:datetime.now(timezone.utc))
        self.lock=threading.RLock();self.wake=threading.Event();self.stop=threading.Event()
        self.online=False;self.busy=False;self.generation=0;self.version=0;self.due=None
        self.last_success=None;self.last_attempt=None;self.failures=0;self.blocked=set();self.clear()
        self.worker=threading.Thread(target=self._run,name='preview-refresh',daemon=True);self.worker.start()
    def clear(self):
        self.schedule_error=None;self.schedule_added=None;self.fixtures=[];self.forecasts=[];self.pending=[];self.sources=[];self.errors={};self.updated=None;self.archive_last=None;self.archive_error=None
    def set_online(self,value):
        if type(value) is not bool: raise ValueError('online must be bool')
        with self.lock:
            if value==self.online: return
            self.online=value;self.generation+=1;self.clear();self.last_success=None;self.last_attempt=None;self.failures=0
            self.due=time.monotonic() if value else None;self.version+=1;self.wake.set()
    def request_refresh(self):
        with self.lock:
            if not self.online: raise PermissionError('Online OFF')
            # Do not queue duplicate requests while a cycle is executing.
            if not self.busy: self.due=time.monotonic();self.version+=1;self.wake.set()
            return self.projection()
    def _allowed(self,g):
        with self.lock: return self.online and self.generation==g and not self.stop.is_set()
    def _load(self,g):
        now=self.clock();d=now.astimezone(ICT).date();y=d.year if d.month>=7 else d.year-1;season=f'{y}-{(y+1)%100:02d}'
        fixtures=[];forecasts=[];pending=[];sources=[];errors={};schedule_rows=[]
        try:evidence,evidence_sha=load_evidence(self.kickoff_file,now)
        except Exception as exc:
            evidence={};evidence_sha=None;errors['kickoff_metadata']=str(exc)
        def fetch(*args):
            if not self._allowed(g): raise PermissionError('refresh cancelled')
            return self.fetch(*args)
        try: rev=revision(fetch)
        except Exception as exc:
            return fixtures,forecasts,pending,sources,dict(errors,revision=str(exc)),schedule_rows
        for league in LEAGUES:
            if not self._allowed(g): break
            try:
                p=plan(season,league,rev)
                raw,ct=fetch('raw.githubusercontent.com',p.url.split('raw.githubusercontent.com',1)[1],p.max_bytes)
                receipt=validate_response(p,status=200,url=p.url,content_type=ct,content_encoding='identity',raw=raw)
                if not self._allowed(g): break
                league_rows=[]
                req,f,w=prepare_preview(raw,season,league,self.clock(),blocked=self.blocked,evidence=evidence,schedule_rows=league_rows)
                for item in league_rows:item.update(source_revision=rev,source_url=p.url,evidence_file_sha256=evidence_sha)
                schedule_rows.extend(league_rows)
                if not self._allowed(g): break
                out=calculate(req)
                o=[dict(b,fixture_id=a['candidate_key'],official=False,scope=SCOPE) for a,b in zip(req,out)]
                fixtures.extend(f);forecasts.extend(o);pending.extend(w)
                sources.append(dict(league=league,url=p.url,revision=rev,sha256=receipt['sha256'],size=len(raw),rows=len(f),pending=len(w)))
            except Exception as exc: errors[league]=str(exc)
        return fixtures,forecasts,pending,sources,errors,schedule_rows
    def _run(self):
        while not self.stop.is_set():
            with self.lock:
                delay=None if self.due is None else max(0,self.due-time.monotonic())
                if not self.online or delay is None or delay>0:
                    self.wake.clear();g=None
                else:
                    g=self.generation;self.busy=True;self.due=None;self.last_attempt=self.clock().isoformat();self.version+=1
            if g is None:
                self.wake.wait(delay);continue
            try: result=self._load(g)
            except Exception as exc: result=([],[],[],[],{'refresh':str(exc)},[])
            with self.lock:
                self.busy=False;self.version+=1
                if self.online and self.generation==g and not self.stop.is_set():
                    self.fixtures,self.forecasts,self.pending,self.sources,self.errors,schedule_rows=result
                    at=self.clock()
                    self.schedule_added=None;self.schedule_error=None
                    if self.schedule_history is not None and self.sources:
                        try:self.schedule_added=self.schedule_history.append(schedule_rows,at)
                        except Exception as exc:self.schedule_error=str(exc)
                    # Drop predictions that expired while the batch was being retrieved.
                    expired_pending=[f for f in self.fixtures if eligible(f,at)=='pending']
                    self.pending.extend(expired_pending)
                    self.fixtures=[f for f in self.fixtures if eligible(f,at)=='upcoming']
                    keys={f['fixture_id'] for f in self.fixtures}
                    self.forecasts=[p for p in self.forecasts if p['fixture_id'] in keys]
                    self.archive_last=None;self.archive_error=None
                    if self.archive is not None and self.sources:
                        try:
                            # Recheck eligibility at commit; a long fetch may cross kickoff.
                            f=[x for x in self.fixtures if eligible(x,at)=='upcoming'];keys={x['fixture_id'] for x in f}
                            self.archive_last=self.archive.append(f,[o for o in self.forecasts if o['fixture_id'] in keys],self.sources,at)
                            self.archive_error=None
                        except Exception as exc:
                            self.archive_error=str(exc);self.archive_last=None
                    self.updated=at.isoformat()
                    if not self.errors: self.last_success=self.updated
                    if self.errors or self.archive_error or self.schedule_error: self.failures+=1
                    else: self.failures=0
                    wait=min(self.interval,self.retry*2**min(self.failures-1,3)) if self.failures else self.interval
                    self.due=time.monotonic()+wait
    def status(self):
        with self.lock:
            now=self.clock()
            return dict(version=self.version,minute=now.isoformat()[:16],online=self.online,busy=self.busy,next_refresh_seconds=None if self.due is None else max(0,int(self.due-time.monotonic())),last_attempt=self.last_attempt,last_success=self.last_success,interval_seconds=self.interval)
    def projection(self):
        with self.lock:
            now=self.clock();f=[x for x in self.fixtures if eligible(x,now)=='upcoming'];keys={x['fixture_id'] for x in f}
            pending=[x for x in self.fixtures+self.pending if eligible(x,now)=='pending'];o=[x for x in self.forecasts if x['fixture_id'] in keys]
            src=[dict(x,rows=sum(y['league']==x['league'] for y in f),pending=sum(y['league']==x['league'] for y in pending)) for x in self.sources]
            return copy.deepcopy(dict(scope=SCOPE,**self.status(),fixtures=f,forecasts=o,pending=pending,sources=src,errors=self.errors,updated_at_untrusted=self.updated,official_forecasts=0,official90=0,checkpoint=None,batches=0,outcomes=[],reports=[],metrics=None,archive_enabled=self.archive is not None,archive_error=self.archive_error,archive_last=self.archive_last,schedule_enabled=self.schedule_history is not None,schedule_error=self.schedule_error,schedule_added=self.schedule_added,kickoff_file_enabled=self.kickoff_file is not None))
    def close(self):
        with self.lock: self.online=False;self.generation+=1;self.due=None;self.clear();self.stop.set();self.wake.set()
        self.worker.join(timeout=1)
