"""Schedule metadata only. No outcomes, model changes or official time admission."""
import re, json, hashlib
from datetime import datetime, date, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from functools import lru_cache
from kickoff_evidence_v2 import SCHEMA as V2_SCHEMA, MAX_BYTES as V2_MAX_BYTES, load_document as load_v2, schedule_binding_matches
UTC=timezone.utc
ICT=timezone(timedelta(hours=7))
OFFSET=r'(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))'
CLOCK=r'(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?'
ZONES={'Europe/London','Europe/Madrid','Europe/Berlin','Europe/Rome','Europe/Paris','UTC'}
def canon(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(x):return hashlib.sha256(canon(x)).hexdigest()
def utc_str(dt):return dt.astimezone(UTC).isoformat(timespec='seconds').replace('+00:00','Z')
def explicit(day,clock):
    if not isinstance(clock,str) or not re.fullmatch(CLOCK+OFFSET,clock) or clock.endswith('-00:00'):return None
    try:return datetime.fromisoformat(day+'T'+clock.replace('Z','+00:00')).astimezone(UTC)
    except (TypeError,ValueError,OverflowError):return None

@lru_cache(maxsize=6)
def source_zone(zone):
    if zone not in ZONES:raise ValueError('unsupported source timezone')
    path=Path(__file__).resolve().parent/'tzdata_iana'/('Etc/UTC' if zone=='UTC' else zone)
    try:
        with path.open('rb') as f:return ZoneInfo.from_file(f,key=zone)
    except (OSError,ValueError) as exc:raise ValueError('bundled IANA timezone data unavailable; supply explicit UTC instead') from exc

def local_to_utc(day,clock,zone):
    if zone not in ZONES or not isinstance(clock,str) or not re.fullmatch(CLOCK,clock):raise ValueError('invalid declared timezone or local time')
    # The zone must be explicitly documented by the source, never inferred from league.
    z=source_zone(zone)
    naive=datetime.fromisoformat(day+'T'+clock)
    possible=set()
    for fold in (0,1):
        aware=naive.replace(tzinfo=z,fold=fold);u=aware.astimezone(UTC)
        if u.astimezone(z).replace(tzinfo=None)==naive:possible.add(u)
    if len(possible)!=1:raise ValueError('ambiguous or nonexistent DST local time; explicit UTC required')
    return possible.pop()

def unique(pairs):
    out={}
    for k,v in pairs:
        if k in out:raise ValueError('duplicate JSON key')
        out[k]=v
    return out

def load_evidence(path,now):
    """Opt-in local metadata from a separately approved source; never accesses network."""
    if path is None:return {},None
    path=Path(path)
    if not path.is_file() or path.is_symlink():raise ValueError('kickoff metadata file missing or symlink')
    with path.open('rb') as h:raw=h.read(V2_MAX_BYTES+1)
    return load_evidence_bytes(raw,now)

def load_evidence_bytes(raw,now):
    if type(raw) is not bytes or len(raw)>V2_MAX_BYTES:raise ValueError('kickoff metadata too large or invalid')
    doc=json.loads(raw,object_pairs_hook=unique,parse_constant=lambda x:(_ for _ in ()).throw(ValueError('invalid constant')))
    if type(doc) is dict and doc.get('schema')==V2_SCHEMA:return load_v2(doc,now),hashlib.sha256(raw).hexdigest()
    if len(raw)>2*1024*1024:raise ValueError('V1 kickoff metadata too large')
    if type(doc) is not dict or set(doc)!={'schema','rights_reference','observations'} or doc['schema']!='BACAZO_KICKOFF_V1':raise ValueError('kickoff evidence schema')
    rights=doc['rights_reference']
    if not isinstance(rights,str) or not rights.strip() or len(rights)>240:raise ValueError('rights reference required')
    rows=doc['observations'];out={}
    if type(rows) is not list or len(rows)>3800:raise ValueError('invalid evidence row count')
    for r in rows:
        if type(r) is not dict or set(r)!={'season','league','home','away','source_date','observed_at_utc','kickoff','timezone','source_reference'}:raise ValueError('evidence row shape')
        if not all(isinstance(v,str) and v and len(v)<=500 for v in r.values()):raise ValueError('evidence field')
        if r['league'] not in ('en','es','de','it','fr') or not re.fullmatch(r'20\d{2}-\d{2}',r['season']):raise ValueError('evidence competition')
        if date.fromisoformat(r['source_date']).isoformat()!=r['source_date']:raise ValueError('evidence date')
        observed=r['observed_at_utc'];obs=explicit(observed[:10],observed[11:]) if len(observed)>11 and observed[10]=='T' and observed.endswith('Z') else None
        if obs is None or obs>now or now-obs>timedelta(hours=48):raise ValueError('stale or future evidence observation')
        if r['timezone']=='EXPLICIT_OFFSET':
            stamp=r['kickoff'];k=explicit(stamp[:10],stamp[11:]) if len(stamp)>11 and stamp[10]=='T' else None
            if k is None:raise ValueError('invalid evidence offset')
        else:
            stamp=r['kickoff']
            if len(stamp)<16 or stamp[10]!='T':raise ValueError('invalid local timestamp')
            k=local_to_utc(stamp[:10],stamp[11:],r['timezone'])
        if abs((k.date()-date.fromisoformat(r['source_date'])).days)>1:raise ValueError('evidence date mismatch')
        key=json.dumps([r['season'],r['league'],r['home'],r['away']],ensure_ascii=False,separators=(',',':'))
        if key in out:raise ValueError('ambiguous duplicate evidence')
        out[key]={'source_date':r['source_date'],'kickoff_utc':utc_str(k),'source_reference':r['source_reference'],'rights_reference':rights,'observed_at_utc':utc_str(obs),'timezone':r['timezone'],'original':r['kickoff'],'evidence_sha256':digest(r)}
    return out,hashlib.sha256(raw).hexdigest()

def resolve(f,evidence=None):
    raw=f.get('source_time_raw');base=explicit(f['date'],raw);ev=(evidence or {}).get(f.get('candidate_key',f.get('fixture_id')))
    utc=None;status='UNVERIFIED_TIME';why='missing time' if not raw else 'missing or invalid timezone';ref=None
    if ev is not None:
        extra=datetime.fromisoformat(ev['kickoff_utc'].replace('Z','+00:00'))
        if ev['source_date']!=f['date'] or (ev.get('evidence_schema')==V2_SCHEMA and not schedule_binding_matches(f,ev)) or (base is not None and base!=extra):status='CONFLICT';why='source date or kickoff disagreement'
        else:utc=extra;status='SUPPLEMENTED';why='owner-supplied evidence; not independently authenticated';ref=dict(ev)
        if status=='CONFLICT':ref=dict(ev)
    elif base is not None:utc=base;status='SOURCE_OFFSET';why='explicit source offset; not official verification'
    vi=utc.astimezone(ICT) if utc else None
    return {'kickoff_utc':(ev['kickoff_utc'] if ev is not None and ev.get('evidence_schema')==V2_SCHEMA else utc_str(utc)) if utc else None,'kickoff_date_ict':vi.date().isoformat() if vi else None,'kickoff_time_ict':vi.strftime('%H:%M:%S') if vi else None,'time_status':status,'time_note':why,'time_evidence':ref}
