"""Isolated synthetic candidate for 3.1–3.3. Never admits real fixtures."""
import base64, hashlib, json, os, re, shutil, sqlite3, stat, subprocess, sys, tempfile
from contextlib import closing
from pathlib import Path
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'baseline'))
from candidate.journal import JournalCandidate, canonical, require, validate, digest, GENESIS, DDL
from vendor.openfootball_adapter import parse_snapshot, unique_object, bad_constant, MAX_BYTES
from prepare_m0b import prepare_snapshot, PARAM_SHA, ENGINE_SHA
TEST_TEAM=re.compile(r'TEST_[A-Z0-9_]{1,40}\Z')
SCOPE='SYNTHETIC_CANDIDATE_ONLY'
DB='TEST_OFFLINE.sqlite'
def sha(b): return hashlib.sha256(b).hexdigest()
def ident(x): return 'TEST_'+sha(canonical(x)).upper()
def event(kind,key,body): return dict(scope=SCOPE,kind=kind,id=key,body=body)
def check_pins():
    for path, expected in [('web/assets/engine.js',ENGINE_SHA),('web/model/parameters.json',PARAM_SHA)]:
        require(sha((ROOT/path).read_bytes())==expected,'model pin mismatch')
def verify_schema(db):
    # Compare the actual persisted definitions, not just the presence of rows.
    expected={}
    for part in re.split(r'(?=CREATE (?:TABLE|TRIGGER) )', DDL):
        part=part.strip().rstrip(';').strip()
        if not part: continue
        m=re.match(r'CREATE (TABLE|TRIGGER) (\w+)',part)
        require(m is not None,'unexpected schema definition')
        expected[(m.group(1).lower(),m.group(2))]=' '.join(part.split())
    actual={(typ,name):' '.join(sql.strip().rstrip(';').split()) for typ,name,sql in db.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL")}
    require(actual==expected,'journal schema/trigger mismatch')

class CheckedJournal(JournalCandidate):
    def verify(self,expected=None):
        verify_schema(self.db)
        return super().verify(expected)

def stage(raw,season,league,reference_day):
    require(type(raw) is bytes and 0<len(raw)<=MAX_BYTES,'file size')
    doc=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique_object,parse_constant=bad_constant)
    require(type(doc) is dict and set(doc)=={'matches'} and type(doc['matches']) is list,'synthetic schedule only: matches')
    for m in doc['matches']:
        require(type(m) is dict and {'date','team1','team2'}<=set(m)<= {'date','team1','team2','time','round'},'score/status/extra fields forbidden')
        require(all(type(m[k]) is str and TEST_TEAM.fullmatch(m[k]) for k in ('team1','team2')),'only artificial TEST_ teams')
        require('round' not in m or type(m['round']) is int,'round must be integer')
    snapshot=parse_snapshot(raw,season=season,league=league)
    prepared=prepare_snapshot(snapshot,reference_day=reference_day)
    require(not prepared['exclusions'],'entire batch rejected: cutoff or nominal date ineligible')
    return snapshot,prepared['requests']
def predict(requests):
    check_pins()
    node=shutil.which('node')
    require(node is not None,'Không tìm thấy Node.js 18+ trong PATH')
    try:
        result=subprocess.run([node,str(ROOT/'calculate.js')],input=canonical(requests),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30,check=True,cwd=ROOT)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('Engine quá thời gian; chưa lưu dự báo') from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError('Engine từ chối dữ liệu; chưa lưu dự báo') from exc
    out=json.loads(result.stdout)
    require(type(out) is list and len(out)==len(requests),'engine length')
    for r,o in zip(requests,out):
        require(o['candidate_key']==r['candidate_key'] and len(o['p_nano'])==3 and all(type(x) is int and 0<=x<=10**9 for x in o['p_nano']) and sum(o['p_nano'])==10**9,'engine response')
    return out
class Store:
    def __init__(self,root,*,create=False):
        self.root=Path(root).resolve(strict=True)
        self.j=CheckedJournal(self.root,DB,create=create)
    def close(self): self.j.close()
    def state(self):
        cp,events=self.j.snapshot(expected=None)
        fixtures={}; forecasts={}; batches={}
        for e in events:
            b=e['body']
            if e['kind']=='FIXTURE': fixtures[e['id']]=b
            elif e['kind']=='FORECAST': forecasts[e['id']]=b
            elif e['kind']=='BATCH': batches[e['id']]=b
            else: raise ValueError('unexpected event in this isolated app')
        require(set(fixtures)==set(forecasts),'fixture/forecast mismatch')
        for key,f in fixtures.items():
            o=forecasts[key]
            require(f.get('fixture_id')==o.get('fixture_id')==key and f.get('batch_id')==o.get('batch_id') and f.get('batch_id') in batches,'fixture/forecast/batch join mismatch')
            require(f.get('candidate_key')==o.get('candidate_key') and o.get('parameter_sha256')==PARAM_SHA and o.get('engine_sha256')==ENGINE_SHA and o.get('official') is False and o.get('scope')=='SYNTHETIC_NUMERICAL_ONLY','forecast scope/pin mismatch')
        return cp,fixtures,forecasts,batches
    def ingest(self,raw,*,season,league,reference_day):
        snapshot,requests=stage(raw,season,league,reference_day)
        cp,fixtures,forecasts,batches=self.state()
        batch=ident([season,league,reference_day,snapshot['source_sha256']])
        if batch in batches: return {'added':0,'duplicate':True,'checkpoint':cp}
        pending=[]; fs=[]
        for f,r in zip(snapshot['fixture_candidates'],requests):
            require(f['candidate_key']==r['candidate_key'],'request alignment')
            key=ident([f['season'],f['league'],f['home'].casefold(),f['away'].casefold()])
            if key in fixtures:
                old=fixtures[key]
                require(all(old[k]==f[k] for k in ('season','league','date','home','away','source_time_raw')),'conflicting fixture: no rewrite')
                continue
            fs.append((key,f)); pending.append(r)
        results=predict(pending) if pending else []
        now=datetime.now(timezone.utc).isoformat()
        bundle=[event('BATCH',batch,dict(source_sha256=snapshot['source_sha256'],season=season,league=league,reference_day=reference_day,raw_base64=base64.b64encode(raw).decode(),row_count=len(requests),recorded_at_untrusted=now))]
        for (key,f),r,o in zip(fs,pending,results):
            bundle.append(event('FIXTURE',key,dict(f,fixture_id=key,batch_id=batch)))
            bundle.append(event('FORECAST',key,dict(o,fixture_id=key,batch_id=batch,model='M0b_k12',parameter_sha256=PARAM_SHA,engine_sha256=ENGINE_SHA,nominal_reference_day=reference_day,recorded_at_untrusted=now,scope='SYNTHETIC_NUMERICAL_ONLY',official=False)))
        cp=self.j.append_bundle(bundle,expected=cp)
        return {'added':len(fs),'duplicate':False,'checkpoint':cp}
    def projection(self):
        cp,fs,ps,bs=self.state()
        return dict(scope='SYNTHETIC_ONLY_NOT_ADMITTED',online=False,official_forecasts=0,official90=0,checkpoint=cp,batches=len(bs),fixtures=list(fs.values()),forecasts=list(ps.values()),outcomes=[],reports=[],metrics=None)
    def backup(self,destination):
        """Caller provides new filename inside same synthetic root. No overwrite."""
        name=str(destination)
        require(re.fullmatch(r'TEST_BACKUP_[A-Z0-9_]+\.sqlite',name),'backup name')
        out=self.root/name
        require(not out.exists() and not out.is_symlink(),'backup exists')
        cp=self.j.verify()
        fd,tmp=tempfile.mkstemp(prefix='TEST_TMP_',dir=self.root); os.close(fd)
        try:
            with closing(sqlite3.connect(tmp)) as target: self.j.db.backup(target)
            probe=sqlite3.connect(tmp)
            try:
                verify_schema(probe)
                require(probe.execute('PRAGMA integrity_check').fetchall()==[('ok',)],'backup integrity')
                prev=GENESIS; count=0
                for seq,kind,identity,link,payload,h in probe.execute('SELECT seq,kind,identity,previous,payload,digest FROM event ORDER BY seq'):
                    count+=1; e=json.loads(payload)
                    require(seq==count and link==prev and validate(e)==payload and (kind,identity)==(e['kind'],e['id']) and h==digest(seq,link,payload),'backup chain');prev=h
                require((count,prev)==cp,'backup checkpoint')
            finally: probe.close()
            with open(tmp,'r+b') as f: os.fsync(f.fileno())
            os.link(tmp,out)
            return {'checkpoint':cp,'sha256':sha(out.read_bytes()),'file':name}
        finally: Path(tmp).unlink(missing_ok=True)
def restore(source_root,backup_name,new_root,expected_sha,expected_checkpoint):
    source=Path(source_root).resolve(strict=True)
    require(source.name.startswith('bacazo_synthetic_') and re.fullmatch(r'TEST_BACKUP_[A-Z0-9_]+\.sqlite',backup_name),'synthetic backup path')
    p=source/backup_name
    require(not p.is_symlink() and p.is_file(),'backup missing')
    raw=p.read_bytes(); require(sha(raw)==expected_sha,'backup sha mismatch')
    dest=Path(new_root).resolve(strict=True)
    require(dest.name.startswith('bacazo_synthetic_') and not any(dest.iterdir()),'empty new synthetic root required')
    out=dest/DB
    owned=None
    try:
        with out.open('xb') as f:
            st=os.fstat(f.fileno()); owned=(st.st_dev,st.st_ino)
            f.write(raw); f.flush(); os.fsync(f.fileno())
        s=Store(dest)
        try: s.j.verify(expected_checkpoint); s.state()
        finally: s.close()
    except BaseException:
        # Only remove the file actually created by this restore attempt.
        if owned is not None:
            try:
                st=out.lstat()
                if stat.S_ISREG(st.st_mode) and (st.st_dev,st.st_ino)==owned:
                    out.unlink()
            except FileNotFoundError:
                pass
        raise
