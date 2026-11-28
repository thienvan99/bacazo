"""Pure staging projection, no model invocation or IO. Not an authorization gate."""
from datetime import date
import re
import json
from vendor.openfootball_adapter import parse_snapshot, LEAGUES, team

MODEL = 'M0b_k12'
CUTOFF = '2026-09-21'
PARAM_SHA = '768f4fc3edb66f6916f815c29de96d14399b18855a160cecbaf235fcda65fc85'
ENGINE_SHA = '9de36d638632dd30eb40292e6350af205b1b62f22d4112a710a122f24b856ba5'

class InvalidStaging(ValueError): pass

def require(condition, message):
    if not condition: raise InvalidStaging(message)

def day(value):
    require(isinstance(value,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}',value), 'invalid day')
    try: return date.fromisoformat(value)
    except ValueError as exc: raise InvalidStaging('invalid calendar day') from exc

def prepare_snapshot(snapshot, *, reference_day):
    """Reference day is a caller-supplied nominal date, not trusted time.
    Only creates non-admitted candidate envelopes for the next stage.
    """
    refday = day(reference_day)
    require(isinstance(snapshot,dict) and set(snapshot)=={'scope','source_sha256','fixture_candidates','outcome_observations'}, 'invalid envelope')
    require(snapshot['scope']=='STAGING_ONLY_NOT_ADMITTED','wrong scope')
    sha = snapshot['source_sha256']
    require(isinstance(sha,str) and re.fullmatch(r'[0-9a-f]{64}',sha), 'invalid source hash')
    fs, os = snapshot['fixture_candidates'],snapshot['outcome_observations']
    require(isinstance(fs,list) and isinstance(os,list) and 0<len(fs)==len(os)<=760,'invalid pairing count')
    lookup={}
    for o in os:
        require(isinstance(o,dict) and set(o)=={'candidate_key','source_status_raw','state','source_score','official90_verified','source_ref'}, 'invalid observation fields')
        k=o['candidate_key']; require(isinstance(k,str) and k not in lookup,'duplicate observation')
        require(o['official90_verified'] is False,'unexpected verification flag')
        s=o['source_score']; require(s is None or isinstance(s,list) and len(s)==2 and all(type(x) is int and 0<=x<=100 for x in s),'invalid source score')
        st=o['source_status_raw']; require(st is None or isinstance(st,str),'invalid status')
        state=o['state']; require(state in ('NO_SCORE_SOURCE','SCORE_SOURCE_UNVERIFIED','CANCELLED_OR_ABANDONED_SOURCE','POSTPONED_OR_SUSPENDED_SOURCE','UNKNOWN_SOURCE_STATUS'),'invalid state')
        require(not (state=='NO_SCORE_SOURCE' and s is not None) and not (state=='SCORE_SOURCE_UNVERIFIED' and s is None),'inconsistent score')
        lookup[k]=o
    requests, exclusions, seen, rows = [], [], set(),set()
    folded = set()
    for f in fs:
        require(isinstance(f,dict) and set(f)=={'candidate_key','season','league','date','home','away','source_time_raw','source_ref'},'invalid fixture fields')
        k=f['candidate_key']; require(isinstance(k,str) and k in lookup and k not in seen,'unmatched or duplicate fixture'); seen.add(k)
        season,l,h,a=f['season'],f['league'],f['home'],f['away']
        require(isinstance(l,str) and l in LEAGUES,'invalid league')
        require(isinstance(season,str) and re.fullmatch(r'20\d{2}-\d{2}',season) and (int(season[:4])+1)%100==int(season[-2:]),'invalid season')
        require(team(h)==h and team(a)==a and h.casefold()!=a.casefold(),'invalid teams')
        folded_key=(season,l,h.casefold(),a.casefold())
        require(folded_key not in folded,'duplicate casefold fixture'); folded.add(folded_key)
        require(k==json.dumps([season,l,h,a],ensure_ascii=False,separators=(',',':')),'candidate key mismatch')
        d=day(f['date']); require(d.year in (int(season[:4]),int(season[:4])+1),'date outside season')
        r=f['source_ref']; o=lookup[k]
        require(isinstance(r,dict) and set(r)=={'source_sha256','row_index','source_path'} and r==o['source_ref'],'source ref mismatch')
        idx=r['row_index']; require(type(idx) is int and 0<=idx<len(fs) and idx not in rows,'invalid source row'); rows.add(idx)
        require(r['source_sha256']==sha and r['source_path']==f'{season}/{l}.1.json','source scope mismatch')
        status=(o['source_status_raw'] or '').strip().casefold()
        reason=None
        if o['source_score'] is not None: reason='HAS_SOURCE_SCORE'
        elif o['state']!='NO_SCORE_SOURCE' or status not in ('','scheduled'): reason='NOT_CLEAR_SCHEDULE_CANDIDATE'
        elif d<day(CUTOFF): reason='BEFORE_MODEL_CUTOFF'
        elif refday<day(CUTOFF): reason='REFERENCE_BEFORE_MODEL_CUTOFF'
        elif d<=refday: reason='NOT_AFTER_NOMINAL_REFERENCE_DAY'
        if reason:
            exclusions.append({'candidate_key':k,'reason':reason}); continue
        requests.append({'scope':'PREPARED_ONLY_NOT_ADMITTED','candidate_key':k,'season':season,'source_ref':r.copy(),'reference_day':reference_day,'parameter_sha256':PARAM_SHA,'engine_sha256':ENGINE_SHA,'input':{'model':MODEL,'league':l,'home':h,'away':a,'date':f['date']}})
    require(seen==set(lookup),'unmatched observation')
    return {'scope':'PREPARED_ONLY_NOT_ADMITTED','requests':requests,'exclusions':exclusions,'runtime':'HOLD'}

def prepare_raw(raw, *, season, league, reference_day):
    return prepare_snapshot(parse_snapshot(raw,season=season,league=league),reference_day=reference_day)
