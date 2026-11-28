"""New synthetic-only journal primitive. NOT B1, not production or approved runtime.
Use only a new, explicitly authorized isolated test directory. No automatic open.
"""
import hashlib, json, re, sqlite3
from pathlib import Path
GENESIS = '0' * 64
KINDS = {'BATCH','FIXTURE','ADMISSION_HOLD','SEEN_SCORE','PREMATURE','FORECAST','OUTCOME','SCORE','FIRST_ELIGIBLE','REPORT','DISCLOSURE','PART','DELIVERY','JOB','CHECKPOINT'}
ID = re.compile(r'TEST_[A-Z0-9_]{1,100}\Z')
class Hold(ValueError): pass

def require(ok, reason):
    if not ok: raise Hold(reason)

def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')

def digest(seq, previous, payload):
    return hashlib.sha256(b'BACAZO_SYNTHETIC_CANDIDATE_V1\0'+canonical([seq, previous, hashlib.sha256(payload).hexdigest()])).hexdigest()

DDL = '''CREATE TABLE event(seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, identity TEXT NOT NULL,
 previous TEXT NOT NULL, payload BLOB NOT NULL, digest TEXT NOT NULL UNIQUE, UNIQUE(kind,identity));
 CREATE TRIGGER no_update BEFORE UPDATE ON event BEGIN SELECT RAISE(ABORT,'append only'); END;
 CREATE TRIGGER no_delete BEFORE DELETE ON event BEGIN SELECT RAISE(ABORT,'append only'); END;
 CREATE TRIGGER no_replace BEFORE INSERT ON event WHEN EXISTS(SELECT 1 FROM event WHERE seq=NEW.seq OR (kind=NEW.kind AND identity=NEW.identity) OR digest=NEW.digest) BEGIN SELECT RAISE(ABORT,'duplicate'); END;'''

def validate(e):
    require(type(e) is dict and set(e)=={'scope','kind','id','body'}, 'event envelope')
    require(e['scope']=='SYNTHETIC_CANDIDATE_ONLY' and e['kind'] in KINDS and type(e['id']) is str and ID.fullmatch(e['id']), 'synthetic scope')
    require(type(e['body']) is dict, 'body')
    # Domain schema, authority, and joins must be validated by the future adapter.
    return canonical(e)

class JournalCandidate:
    def __init__(self, root, filename, *, create=False):
        root=Path(root).resolve(strict=True)
        require(root.is_dir() and root.name.startswith('bacazo_synthetic_'), 'isolated synthetic root required')
        require(type(filename) is str and re.fullmatch(r'TEST_[A-Z0-9_]+\.sqlite',filename), 'test filename')
        p=root/filename
        require(not p.is_symlink() and not any((root/(filename+s)).exists() for s in ('-wal','-shm','-journal')), 'sidecar/symlink requires review') if create else require(not p.is_symlink(), 'symlink')
        require(p.exists() != create, 'create/open mismatch')
        if create: p.touch(exist_ok=False,mode=0o600)
        self.db=sqlite3.connect(p.as_uri()+'?mode=rw',uri=True,isolation_level=None,timeout=5)
        try:
            self.db.execute('PRAGMA recursive_triggers=ON')
            self.db.execute('PRAGMA synchronous=FULL')
            if create: self.db.executescript('BEGIN IMMEDIATE;'+DDL+'COMMIT;')
            self.verify()
        except BaseException:
            self.db.close(); raise
    def close(self): self.db.close()
    def verify(self, expected=None):
        require(self.db.execute('PRAGMA integrity_check').fetchall()==[('ok',)],'integrity')
        previous=GENESIS; count=0
        for seq,kind,identity,link,raw,h in self.db.execute('SELECT seq,kind,identity,previous,payload,digest FROM event ORDER BY seq'):
            count+=1; e=json.loads(raw)
            require(seq==count and link==previous and validate(e)==raw and (kind,identity)==(e['kind'],e['id']) and h==digest(seq,link,raw),'chain mismatch')
            previous=h
        actual=(count,previous)
        require(expected is None or actual==tuple(expected),'expected checkpoint mismatch')
        return actual
    def append_bundle(self, events, *, expected):
        require(type(events) is list and events and expected is not None,'bundle/checkpoint required')
        staged=[(e,validate(e)) for e in events]
        require(len({(e['kind'],e['id']) for e,_ in staged})==len(staged),'duplicate in bundle')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            count,previous=self.verify(expected)
            for e,raw in staged:
                k,i=e['kind'],e['id']; old=self.db.execute('SELECT payload FROM event WHERE kind=? AND identity=?',(k,i)).fetchone()
                if old:
                    require(old[0]==raw,'same identity different bytes HOLD'); continue
                count+=1; h=digest(count,previous,raw)
                self.db.execute('INSERT INTO event VALUES(?,?,?,?,?,?)',(count,k,i,previous,raw,h)); previous=h
            result=self.verify((count,previous)); self.db.execute('COMMIT'); return result
        except BaseException:
            if self.db.in_transaction:self.db.execute('ROLLBACK')
            raise
    def snapshot(self, *, expected):
        self.db.execute('BEGIN')
        try:
            checkpoint=self.verify(expected)
            events=[json.loads(r[0]) for r in self.db.execute('SELECT payload FROM event ORDER BY seq')]
            self.db.execute('COMMIT'); return checkpoint,events
        except BaseException:
            if self.db.in_transaction:self.db.execute('ROLLBACK')
            raise
