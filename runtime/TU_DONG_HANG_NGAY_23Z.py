# -*- coding: utf-8 -*-
"""R41 23X: automated daily statistical QA evidence, *not* B6 admission.

The existing 22/24-Nov evidence stays byte-identical. All new day and fixture
records are append-only with SHA evidence. No model/UI/B6 implementation is edited.
One live Owner snapshot is the only permitted forecasting source; never create a
retrospective prediction or silently turn an unverified reference into kickoff proof.
"""
from __future__ import annotations
import concurrent.futures, hashlib, hmac, json, math, os, re, sys, threading, time
from datetime import datetime, timedelta, timezone
from functools import cache
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'QA_DOI_CHIEU_24NOV'))
import qa_24z as u
import DONG_BO_DANH_MUC_23W as w
old=u.old
BASE=ROOT/'QA_DOI_CHIEU_HANG_NGAY'
PRED=BASE/'DU_BAO_DA_LUU'
RESULT=BASE/'KET_QUA_THUC_TE'
PROOF=BASE/'CHUNG_CU'
LOCK=threading.RLock()
# Verified routing is not implied merely by having an ESPN league slug.
# Unsupported or absent provider coverage produces WAIT_RESULT_VERIFICATION.
ESPN={
 'en':'eng.1','en.2':'eng.2','en.3':'eng.3','en.4':'eng.4',
 'es':'esp.1','es.2':'esp.2','de':'ger.1','de.2':'ger.2',
 'it':'ita.1','it.2':'ita.2','fr':'fra.1','fr.2':'fra.2',
 'nl.1':'ned.1','pt.1':'por.1','at.1':'aut.1','at.2':'aut.2',
 'be.1':'bel.1','ch.1':'sui.1','sco.1':'sco.1','tr.1':'tur.1',
}
SOURCE_MODEL={'en':'en.1','es':'es.1','de':'de.1','it':'it.1','fr':'fr.1',
 'nl':'nl.1','pt':'pt.1'}
TRUSTED={'SOURCE_OFFSET','SUPPLEMENTED'}
REVIEW_STATUSES=('all','REVIEWED_FINAL_90','WAIT_RESULT','WAIT_RESULT_VERIFICATION','WAIT_RESULT_CONFLICT','NO_PREDICTION','EXCLUDED')
CURRENT_SCHEMA='BALL20V2_FORECAST_ROW_V1'
FORECAST2_SCHEMA='BACAZO_FORECAST2_SHIN_POISSON_V1'
_COLLECT_TURN=0
_LAST={'state':'NOT_CHECKED','network':'NOT_CHECKED','captured':0,'verified':0,'errors':[], 'last_cycle_utc':None}

def utcnow():return datetime.now(timezone.utc)
def fmt(dt):return dt.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
def need(ok,tag):
    if not ok:raise ValueError(tag)
def valid_day(day):
    return old.check_day(day)
def rid_path(directory,day,ident):
    need(re.fullmatch(r'r41:[0-9a-f]{64}',ident) is not None,'BAD_ROW_ID')
    return directory/day/(ident[4:]+'.json')
def record_hash_path(day,ident,which):
    return PROOF/day/(ident[4:]+'.'+which+'.sha256.json')
def save_immutable(path,data):
    need(path.resolve().is_relative_to(BASE.resolve()),'OUTSIDE_STORAGE')
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        with path.open('xb') as handle:
            handle.write(old.jbytes(data));handle.flush();os.fsync(handle.fileno())
        return True
    except FileExistsError:
        return False

def _checked_row(path,manifest,expected_schema):
    need(manifest.is_file(),'MISSING_SHA_EVIDENCE:'+path.name)
    m=old.load(manifest)
    need(hmac.compare_digest(m['sha256'],old.sha(path)),'TAMPERED_ROW:'+path.name)
    row=old.load(path)
    need(row['schema'] in (expected_schema,'BALL20V2_RESULT_ROW_V2') if expected_schema=='BALL20V2_RESULT_ROW_V1' else row['schema']==expected_schema,'BAD_SCHEMA')
    return row

def rows_for(day,which='forecast'):
    valid_day(day)
    folder=PRED if which=='forecast' else RESULT
    schema=CURRENT_SCHEMA if which=='forecast' else 'BALL20V2_RESULT_ROW_V1'
    acc=[];seen=set()
    for p in sorted((folder/day).glob('*.json')):
        need(re.fullmatch('[0-9a-f]{64}\\.json',p.name) is not None,'BAD_RECORD_FILENAME')
        ident='r41:'+p.stem
        row=_checked_row(p,record_hash_path(day,ident,which),schema)
        need(row['fixture_id']==ident and row['day_ict']==day and ident not in seen,'INVALID_ROW_ID')
        seen.add(ident)
        if which=='forecast':
            need(old.parse_utc(row['computed_utc'])<old.parse_utc(row['kickoff_utc']),'AFTER_KICKOFF_FORECAST')
            need(abs(sum(row['probabilities_1x2'].values())-1)<1e-6,'INVALID_PROBABILITY')
            need(len(row['top_scores'])==3,'INVALID_TOP_SCORES')
            need(old.parse_utc(row['kickoff_utc']).astimezone(old.ICT).date().isoformat()==day,
                 'KICKOFF_DAY_MISMATCH')
        else:
            need(row['status']=='FINAL_90','INVALID_RESULT')
            if row.get('verification')=='ESPN_FINAL90_SDB_NOT_FOUND_QA':
                need(row['schema']=='BALL20V2_RESULT_ROW_V2','INVALID_RESULT_SCHEMA_VERSION')
                need(len(row['source_refs'])==1 and row['source_refs'][0]['name']=='ESPN' and
                     str(row['source_refs'][0].get('event_id','')).isdecimal() and
                     row.get('secondary_evidence',{}).get('status')=='HTTP_JSON_OK_FIXTURE_NOT_FOUND',
                     'INVALID_SINGLE_SOURCE_EVIDENCE')
            else:
                need(row['schema']=='BALL20V2_RESULT_ROW_V1','INVALID_RESULT_SCHEMA_VERSION')
                need(row.get('verification')=='TWO_INDEPENDENT_PUBLIC_SOURCES' and
                     len(row['source_refs'])==2 and
                     ({r['name'] for r in row['source_refs']} in (
                         {'ESPN','TheSportsDB'},{'ESPN','Premier League'}) or
                      row['league_code']=='ch.1' and
                      {r['name'] for r in row['source_refs']}=={'TheSportsDB','OpenMatchday'}),'INVALID_PROVIDERS')
            need(type(row['score90']) is list and len(row['score90'])==2 and
                 all(type(v) is int and 0<=v<=100 for v in row['score90']),'INVALID_FINAL_SCORE')
            booked=old.parse_utc(row['kickoff_utc'])
            verified=old.parse_utc(row.get('verified_kickoff_utc',row['kickoff_utc']))
            need(abs(verified-booked)<=timedelta(hours=36),'RESULT_KICKOFF_OUTSIDE_SEARCH_WINDOW')
            need(old.parse_utc(row['observed_utc'])>=verified+timedelta(minutes=110),
                 'RESULT_OBSERVED_TOO_EARLY')
        acc.append(row)
    return acc

def source_date(f):
    return w.day_ict(f)
def source_time(f):
    stamp=w.utc_from_source(f)
    try:return old.parse_utc(stamp) if stamp else None
    except (TypeError,ValueError):return None

def canonical(f,day):
    code=f.get('league');model_code=SOURCE_MODEL.get(code,code)
    need(model_code in (set(old.CODES.values())|{'at.2'}),'UNKNOWN_LEAGUE_CODE')
    name=old.APPROVED_LEAGUE_NAMES.get(code) or old.APPROVED_LEAGUE_NAMES.get(model_code)
    if not name and model_code=='at.2':name='Austrian 2. Liga'
    if not name:
        name=next((n for k,n in old.APPROVED_LEAGUE_NAMES.items() if old.CODES.get(k)==model_code),None)
    need(name is not None,'NO_LEAGUE_NAME')
    stamp=source_time(f)
    x={'league_code':code,'league_name':name,'home':f['home'],'away':f['away'],
       'kickoff_utc':fmt(stamp) if stamp is not None else None,'season':f['season']}
    x['fixture_id']=old.pair_key(x,day,x['season'])
    return x

def already_saved_legacy(day,f):
    if day!='2026-11-24':return False
    # Explicit aliases, never approximate fuzzy joins.
    for p in u.validated_forecast()['rows']:
        if w.compatible(f,p):return True
    return False

def capture(state,at=None,trial_predict=None):
    """Capture genuine owner model preview only, never use retrospective QA displays."""
    at=at or utcnow()
    need(at.tzinfo is not None,'CLOCK_TZ_REQUIRED')
    if state.get('source_kind')!='LIVE_CAPTURE':
        return {'captured':0,'blocked':'NO_LIVE_CAPTURE','eligible':0,'missing_preview':0}
    predicted={p.get('fixture_id'):p for p in state.get('model_predictions',[]) if isinstance(p,dict)}
    count=eligible=missing=0;seen=set();day_cache={}
    with LOCK:
        for f in state.get('fixtures',[]):
            try:
                if f.get('source_provider')=='owner-schedule':continue
                if f.get('calendar_kind') in ('CONFLICT','INACTIVE','UNKNOWN'):continue
                day=source_date(f)
                if not isinstance(day,str) or not old.ISO_DAY.fullmatch(day):continue
                kickoff=source_time(f)
                if kickoff is None:continue
                # Bound the work to near-future fixtures. The run repeats every 10 minutes.
                if not timedelta(0)<kickoff-at<=timedelta(days=3):continue
                kind=f.get('calendar_kind')
                if kind not in TRUSTED|{'LOCAL_ASSUMPTION'}:continue
                if kind=='LOCAL_ASSUMPTION' and kickoff-at<=timedelta(hours=2):continue
                x=canonical(f,day);ident=x['fixture_id']
                need(ident not in seen,'AMBIGUOUS_FIXTURE_IN_SNAPSHOT');seen.add(ident)
                if already_saved_legacy(day,f):continue
                if day not in day_cache:
                    day_cache[day]=rows_for(day)
                # A revised kickoff must not manufacture a second pre-match
                # prediction for the same league/teams/day.
                if any(r['season']==x['season'] and r['league_code']==x['league_code']
                       and r['home'].casefold()==x['home'].casefold()
                       and r['away'].casefold()==x['away'].casefold()
                       for r in day_cache[day]):continue
                if rid_path(PRED,day,ident).is_file():continue
                eligible+=1
                model=predicted.get(f.get('candidate_key'))
                if not model or model.get('status')!='PREVIEW_ONLY' or model.get('qa_analysis_scope') or model.get('prematch_forecast') is False:
                    missing+=1;continue
                if len(model.get('top_scores') or [])!=3 or abs(sum(model['probabilities_1x2'].values())-1)>1e-6:
                    missing+=1;continue
                if any(v.get('home_goals') is None or v.get('away_goals') is None for v in model['top_scores']):
                    missing+=1;continue
                trial = trial_predict(f, model) if trial_predict is not None else None
                # Recheck the capture clock immediately before persisting.
                saved=utcnow()
                if saved>=kickoff or (kind=='LOCAL_ASSUMPTION' and kickoff-saved<=timedelta(hours=2)):continue
                row={**x,'schema':CURRENT_SCHEMA,'day_ict':day,'computed_utc':fmt(saved),
                    'forecast_origin':'OWNER_LIVE_CAPTURE_PRE_KICKOFF_QA',
                    'kickoff_evidence':kind, 'kickoff_status':'VERIFIED_SOURCE_CLOCK' if kind in TRUSTED else 'REFERENCE_CLOCK_ONLY',
                    'source_candidate_key':f['candidate_key'], 'source_revision':state.get('revision'),
                    'model':model['model'],'status':'PREVIEW_ONLY',
                    'probabilities_1x2':model['probabilities_1x2'],
                    'top_scores':model['top_scores'],'data_quality':model.get('data_quality') or {'status':'UNKNOWN','warnings':[]},
                    'expected_goals':model.get('expected_goals') or {}}
                if trial is not None:
                    row['model_trial'] = trial
                p=rid_path(PRED,day,ident)
                if save_immutable(p,row):
                    save_immutable(record_hash_path(day,ident,'forecast'),{'sha256':old.sha(p),'day_ict':day,'fixture_id':ident})
                    count+=1
                    day_cache[day].append(row)
            except (ValueError,KeyError,TypeError):
                continue
    return {'captured':count,'eligible':eligible,'missing_preview':missing}

def forecast2_path(day, ident):
    return rid_path(BASE / 'DU_BAO_2_SHIN', day, ident)


def valid_forecast2_scores(top3):
    return (type(top3) is list and len(top3) == 3
            and all(type(score) is list and len(score) == 2
                    and all(type(goal) is int and 0 <= goal <= 100 for goal in score) for score in top3)
            and len({tuple(score) for score in top3}) == 3)


def read_forecast2(day, ident):
    path = forecast2_path(day, ident)
    if not path.is_file():
        return None
    evidence = old.load(path)
    row = evidence['row']
    need(hmac.compare_digest(evidence['sha256'], old.digest(row)), 'TAMPERED_FORECAST2:' + path.name)
    saved = old.parse_utc(row['computed_utc'])
    need(row['schema'] == FORECAST2_SCHEMA and row['day_ict'] == day and row['fixture_id'] == ident
         and valid_forecast2_scores(row['top3']) and old.parse_utc(row['observed_utc']) <= saved
         and saved < min(old.parse_utc(row['kickoff_utc']), old.parse_utc(row['source_kickoff_utc'])),
         'INVALID_FORECAST2')
    return row


def forecast2_fixtures(fixtures, at):
    changes = schedule_changes()
    for fixture in fixtures:
        if fixture.get('source_provider') in ('owner-schedule', 'qa-forecast-capture'):
            continue
        if fixture.get('calendar_kind') not in TRUSTED | {'LOCAL_ASSUMPTION'}:
            continue
        kickoff = source_time(fixture)
        if kickoff is None or not timedelta(0) < kickoff - at <= timedelta(days=3):
            continue
        day = kickoff.astimezone(old.ICT).date().isoformat()
        try:
            identity = canonical(fixture, day)
        except (KeyError, TypeError, ValueError):
            continue
        ident = identity['fixture_id']
        correction = changes.get(ident)
        if correction and correction['kickoff_utc'] != identity['kickoff_utc']:
            continue
        if rid_path(RESULT, day, ident).is_file():
            continue
        yield fixture, day, kickoff, ident


def capture_forecast2(state, forecasts, at=None):
    """Save a second prediction beside its exact R41 fixture without rewriting R41."""
    at = at or utcnow()
    if state.get('source_kind') != 'LIVE_CAPTURE':
        return 0
    ledgers = {}
    count = 0
    with LOCK:
        for fixture, day, kickoff, ident in forecast2_fixtures(state['fixtures'], at):
            forecast = forecasts.get(fixture['candidate_key'])
            if not forecast or forecast2_path(day, ident).is_file():
                continue
            scores = forecast.get('top3')
            try:
                observed = old.parse_utc(forecast['observed_utc'])
                provider_kickoff = old.parse_utc(forecast['kickoff_utc'])
            except (KeyError, TypeError, ValueError):
                continue
            if not valid_forecast2_scores(scores) or abs(provider_kickoff - kickoff) > timedelta(minutes=20):
                continue
            if day not in ledgers:
                ledgers[day] = {row['fixture_id'] for row in rows_for(day)}
            if ident not in ledgers[day]:
                continue
            saved = utcnow().replace(microsecond=0)
            if not observed <= saved < min(kickoff, provider_kickoff):
                continue
            row = {'schema': FORECAST2_SCHEMA, 'fixture_id': ident, 'day_ict': day,
                   'computed_utc': fmt(saved), 'kickoff_utc': fmt(kickoff), 'top3': scores,
                   'observed_utc': forecast['observed_utc'], 'source_kickoff_utc': forecast['kickoff_utc']}
            count += save_immutable(forecast2_path(day, ident), {'sha256': old.digest(row), 'row': row})
    return count


def forecast2_for_home(fixtures, at):
    forecasts = {}
    for fixture, day, kickoff, ident in forecast2_fixtures(fixtures, at):
        row = read_forecast2(day, ident)
        if row and row['kickoff_utc'] == fmt(kickoff):
            cutoff = min(kickoff, old.parse_utc(row['source_kickoff_utc']))
            if at < cutoff:
                forecasts[fixture['candidate_key']] = {'top3': row['top3'], 'kickoff_utc': fmt(cutoff),
                                                       'computed_utc': row['computed_utc']}
    return forecasts


def _provider_matches(forecasts,fetch=None,at=None,*,swiss_results=None):
    # Exactly the same result policy for all newly captured dates.
    import XAC_MINH_KET_QUA_23Z as v
    return v.resolve(forecasts,u,ESPN,fetch=fetch,at=at or utcnow(),swiss_results=swiss_results)


def schedule_changes():
    path=BASE/'LICH_KET_QUA.json'
    return old.load(path) if path.is_file() else {}


def review_days():
    return {p.name for p in PRED.glob('20??-??-??') if p.is_dir()} | {
        old.parse_utc(item['kickoff_utc']).astimezone(old.ICT).date().isoformat()
        for item in schedule_changes().values()
    }


def review_evidence(day):
    """Project forecasts to the verified schedule without moving their sealed files."""
    changes=schedule_changes()
    origins={day}
    origins.update(item['original_day'] for item in changes.values()
                   if old.parse_utc(item['kickoff_utc']).astimezone(old.ICT).date().isoformat()==day)
    selected={}
    for origin in sorted(origins):
        forecasts=rows_for(origin)
        results={r['fixture_id']:r for r in rows_for(origin,'result')}
        need(set(results).issubset({p['fixture_id'] for p in forecasts}),'ORPHAN_RESULTS')
        for p in forecasts:
            r=results.get(p['fixture_id'])
            change=changes.get(p['fixture_id'],{})
            stamp=r.get('verified_kickoff_utc',r['kickoff_utc']) if r else change.get('kickoff_utc',p['kickoff_utc'])
            kickoff=old.parse_utc(stamp)
            if kickoff.astimezone(old.ICT).date().isoformat()!=day:
                continue
            before_kickoff=old.parse_utc(p['computed_utc'])<kickoff
            projected=dict(p,day_ict=day,kickoff_utc=stamp,
                           schedule_corrected=stamp!=p['kickoff_utc'],pre_match_valid=before_kickoff)
            secondary = read_forecast2(origin, p['fixture_id'])
            if secondary:
                need(secondary['kickoff_utc'] == p['kickoff_utc'], 'FORECAST2_KICKOFF_MISMATCH')
                projected['forecast2'] = secondary
                projected['forecast2_pre_match_valid'] = before_kickoff and old.parse_utc(secondary['computed_utc']) < kickoff
            result=dict(r,day_ict=day,kickoff_utc=stamp) if r and before_kickoff else None
            key=(p['league_name'],p['home'].casefold(),p['away'].casefold())
            priority=(before_kickoff,result is not None,stamp==p['kickoff_utc'])
            if key not in selected or priority>selected[key][0]:
                selected[key]=(priority,projected,result)
    return [(p,r) for _,p,r in selected.values()]


def collect(days=None,fetch=None,at=None,*,swiss_results=None):
    """Round-robin catch-up: handles arbitrary dates without a fixed day or request burst."""
    global _COLLECT_TURN
    at=at or utcnow()
    provided=days is not None
    if not provided:
        days=sorted(p.name for p in PRED.glob('20??-??-??') if p.is_dir())
    all_pending=[];saved=[];all_errors=[]
    # Batches within the same cycle share one successful reading per feed URL.
    fetch_cycle=cache(fetch or u.read_json_https)
    if swiss_results is not None:
        swiss_results=cache(swiss_results)
    with LOCK:
        from XAC_MINH_KET_QUA_23Z import corrected_kickoff
        previous_changes=schedule_changes()
        changes=previous_changes.copy()
        by_day={}
        for day in days:
            known={x['fixture_id'] for x in rows_for(day,'result')}
            for p in rows_for(day):
                if p['fixture_id'] in known:continue
                if at>=old.parse_utc(p['kickoff_utc'])+timedelta(minutes=110):
                    by_day.setdefault(day,[]).append(p)
        pending_days=sorted(by_day)
        if not provided and pending_days:
            yesterday=(at.astimezone(old.ICT).date()-timedelta(days=1)).isoformat()
            recent=[day for day in pending_days if day>=yesterday]
            older=[day for day in pending_days if day<yesterday]
            if older:
                index=_COLLECT_TURN%len(older)
                recent+=(older[index:]+older[:index])[:3-len(recent)]
            pending_days=recent
            _COLLECT_TURN+=1
        for day in pending_days:
            # A single date can have many leagues; process groups of at most
            # 15 games to bound request bursts, no arbitrary 24-Nov special case.
            for start in range(0,len(by_day[day]),15):
                outstanding=by_day[day][start:start+15]
                all_pending.extend(outstanding)
                effective=[]
                for p in outstanding:
                    ident=p['fixture_id']
                    choice=changes.get(ident)
                    if (p.get('kickoff_status')=='REFERENCE_CLOCK_ONLY' and p['league_code'] in ESPN
                            and not (swiss_results is not None and p['league_code']=='ch.1')):
                        correction=corrected_kickoff(p,u,ESPN[p['league_code']],fetch_cycle,choice)
                        if correction:
                            choice=dict(correction,original_day=day)
                            changes[ident]=choice
                    if choice is None:
                        effective.append(p)
                        continue
                    kickoff=old.parse_utc(choice['kickoff_utc'])
                    if old.parse_utc(p['computed_utc'])<kickoff:
                        effective.append(dict(p,kickoff_utc=choice['kickoff_utc'],espn_event_id=choice['event_id']))
                matched,errors=_provider_matches(effective,fetch=fetch_cycle,at=at,swiss_results=swiss_results)
                all_errors.extend(errors)
                for p in outstanding:
                    item=matched.get(p['fixture_id'])
                    if item is None:continue
                    ident=p['fixture_id'];current_day=p['day_ict']
                    result={'schema':('BALL20V2_RESULT_ROW_V2' if item.get('verification')=='ESPN_FINAL90_SDB_NOT_FOUND_QA' else 'BALL20V2_RESULT_ROW_V1'),'fixture_id':ident,'day_ict':current_day,
                        'season':p['season'],'league_code':p['league_code'],'league_name':p['league_name'],
                        'home':p['home'],'away':p['away'],'kickoff_utc':p['kickoff_utc'],
                        'status':'FINAL_90','score90':item['score90'],'observed_utc':fmt(at),
                        'verification':item['verification'],'source_refs':item['source_refs'],
                        **({'secondary_evidence':item['secondary_evidence']} if item.get('secondary_evidence') else {})}
                    if item.get('verified_kickoff_utc'):
                        result['verified_kickoff_utc']=item['verified_kickoff_utc']
                    elif ident in changes:
                        result['verified_kickoff_utc']=changes[ident]['kickoff_utc']
                    path=rid_path(RESULT,current_day,ident)
                    if save_immutable(path,result):
                        save_immutable(record_hash_path(current_day,ident,'result'),
                            {'sha256':old.sha(path),'day_ict':current_day,'fixture_id':ident})
                        saved.append(ident)
        if changes!=previous_changes:
            pending=BASE/'LICH_KET_QUA.tmp'
            pending.write_bytes(old.jbytes(changes))
            pending.replace(BASE/'LICH_KET_QUA.json')
    return {'new_results':len(saved),'attempted':len(all_pending),
        'pending':len(all_pending)-len(saved),'provider_errors':all_errors}

def report_rows(day):
    now=utcnow()
    rows=[]
    for p,result in review_evidence(day):
        result=result or {}
        score=result.get('score90')
        probs=p['probabilities_1x2'];pick=max(probs,key=probs.get)
        actual_1=('home_win' if score[0]>score[1] else 'away_win' if score[0]<score[1] else 'draw') if score else None
        rank=next((i for i,x in enumerate(p['top_scores'],1) if score==[x['home_goals'],x['away_goals']]),0) if score else None
        status='WAIT_RESULT'
        if not p['pre_match_valid']:
            status='EXCLUDED'
        elif score is not None:
            status='REVIEWED_FINAL_90'
        elif now>=old.parse_utc(p['kickoff_utc'])+timedelta(minutes=170):
            status='WAIT_RESULT_VERIFICATION'
        reason=('Dự báo đã lưu: '+{'home_win':'1','draw':'X','away_win':'2'}[pick]
            +' · Top 3: '+', '.join(x['score'] for x in p['top_scores'])+' · '+p['kickoff_status'])
        if result.get('verification')=='ESPN_FINAL90_SDB_NOT_FOUND_QA':
            reason+=' · Kết quả ESPN nguồn đơn (QA, chưa nhập B6)'
        if p['schedule_corrected']:
            reason+=' · Giờ đấu cập nhật theo ESPN'
        if status=='EXCLUDED':
            reason+=' · Dự báo lưu sau giờ khai cuộc đã xác minh'
        elif status=='WAIT_RESULT_VERIFICATION':
            reason+=' · Chưa xác minh được tỷ số theo lịch đã lưu'
        rows.append({'period_id':day,'league':p['league_name'],'home':p['home'],'away':p['away'],'kickoff_utc':p['kickoff_utc'],
            'status':status,
            'reason':reason,
            'score90':score,'rank':rank,'correct_1x2':(pick==actual_1) if score else None,'has_prediction':True,
            'quality':p['data_quality'].get('status','UNKNOWN'),
            'warning_codes':[x['code'] for x in p['data_quality'].get('warnings',[]) if isinstance(x,dict) and 'code' in x],
            '_prediction':p})
    return rows

def build_summary(rows):
    scored=[r for r in rows if r['status']=='REVIEWED_FINAL_90'];n=len(scored)
    totals={'locked':sum(r['has_prediction'] for r in rows),'with_prediction':sum(r['has_prediction'] for r in rows),
        'scored':n,'excluded':sum(r['status']=='EXCLUDED' for r in rows),
        'pending':sum(r['has_prediction'] and r['status'].startswith('WAIT_RESULT') for r in rows),
        'no_prediction':sum(not r['has_prediction'] for r in rows),
        'correct_1x2':sum(bool(r['correct_1x2']) for r in scored),
        'top1':sum(r['rank']==1 for r in scored),'top2':sum(0<(r['rank'] or 0)<=2 for r in scored),
        'top3':sum((r['rank'] or 0)>0 for r in scored),'brier':None,'log_loss':None}
    if n:
        brier=loss=0.0
        for r in scored:
            score=r['score90'];real='home_win' if score[0]>score[1] else 'away_win' if score[0]<score[1] else 'draw'
            probs=r['_prediction']['probabilities_1x2']
            brier+=sum((v-(k==real))**2 for k,v in probs.items());loss-=math.log(max(probs[real],1e-15))
        totals['brier']=brier/n;totals['log_loss']=loss/n
    return totals

def day_report(day):
    rows=report_rows(day)
    totals=build_summary(rows)
    for r in rows:r.pop('_prediction',None)
    return {'scope':'QA_DAILY_STATISTICS_23X','official':False,'periods':[{'period_id':day,'status':'SUMMARY',
       'unknown_time_count':0,'source_count':(2 if any(r and r.get('verification')=='TWO_INDEPENDENT_PUBLIC_SOURCES' for _,r in review_evidence(day)) else 1 if totals['scored'] else 0),'locked_count':totals['locked']}],
       'totals':totals,'rows':rows,'row_count':len(rows),'page':1,'page_size':100,
       'audit_events':[],'storage':{'status':f'DU_BAO_DA_LUU/{day} + KET_QUA_THUC_TE/{day}',
       'last_error':None,'official':False},'leagues':sorted({r['league'] for r in rows})}

def diagnostic():return dict(_LAST)

def cycle(state,fetch=None,at=None):
    try:
        c=capture(state,at=at);r=collect(fetch=fetch,at=at)
        _LAST.update({'state':state.get('source_kind'),'network':('NOT_NEEDED' if not r['attempted'] else 'CHECKED' if not r['provider_errors'] else 'PARTIAL_OR_UNAVAILABLE'),
            'captured':c['captured'],'eligible':c.get('eligible',0),'missing_preview':c.get('missing_preview',0),
            'verified':r['new_results'],'errors':r['provider_errors'][:50], 'last_cycle_utc':fmt(at or utcnow())})
    except (ValueError,OSError,KeyError,TypeError) as exc:
        _LAST.update({'state':'ERROR','errors':[{'reason':type(exc).__name__,'detail':str(exc)[:200]}], 'last_cycle_utc':fmt(at or utcnow())})
    return diagnostic()
