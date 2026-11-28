# -*- coding: utf-8 -*-
"""23W QA fixture catalog shared by HOME and DAILY REVIEW, without changing the R41 UI/model.

Source fixtures are NOT proof of a verified kickoff; captured forecasts are immutable,
not promoted to B6 locks. Source-only fixtures are reported as NO_PREDICTION.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
import sys

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'QA_DOI_CHIEU_24NOV'))
import qa_24u as u
old=u.old
DAY='2026-11-24'
DEST=ROOT/'QA_DOI_CHIEU_24NOV'/'DANH_MUC_CHUNG'


def normalized(text):
    return re.sub(r'\s+',' ',str(text).strip()).casefold()


def compatible(f,p):
    """ONLY explicit provider team aliases, league and season; no fuzzy pairing."""
    src=f.get('league','')
    code=p['league_code']
    return (src in (code,old.CODES.get(code)) and
            f.get('season')==p.get('season') and
            u.name_ok(f.get('home',''),p['home']) and
            u.name_ok(f.get('away',''),p['away']))


def day_ict(f):
    kind=f.get('calendar_kind')
    if kind in ('CONFLICT','INACTIVE','UNKNOWN'):
        return f.get('date')
    stamp=f.get('calendar_kickoff_utc')
    if isinstance(stamp,str):
        try:
            dt=datetime.fromisoformat(stamp.replace('Z','+00:00'))
            if dt.tzinfo is not None and dt.utcoffset() is not None:
                return dt.astimezone(old.ICT).date().isoformat()
        except ValueError:pass
    return f.get('calendar_date_ict') or f.get('date')


def utc_from_source(f):
    stamp=f.get('calendar_kickoff_utc')
    if isinstance(stamp,str):
        try:
            dt=datetime.fromisoformat(stamp.replace('Z','+00:00'))
            if dt.tzinfo is not None and dt.utcoffset() is not None:
                return dt.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
        except ValueError:pass
    date=f.get('calendar_date_ict');clock=f.get('calendar_time_ict')
    if isinstance(date,str) and isinstance(clock,str):
        try:
            dt=datetime.fromisoformat(date+'T'+clock).replace(tzinfo=old.ICT)
            return dt.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
        except ValueError:pass
    return None


def unique_source(state):
    fixtures=state.get('fixtures') or []
    if not isinstance(fixtures,list):raise ValueError('BAD_SOURCE_FIXTURES')
    by={}
    for f in fixtures:
        if not isinstance(f,dict) or day_ict(f)!=DAY or f.get('calendar_kind')=='INACTIVE':continue
        key=f.get('candidate_key')
        if not isinstance(key,str) or not key:continue
        if key in by:raise ValueError('DUPLICATED_SOURCE_ID')
        by[key]=f
    return list(by.values())


def catalog(state):
    """Pure merge; never alter existing forecast/result JSON or underlying source state."""
    pred=u.validated_forecast()
    source=unique_source(state)
    used=set();saved={};items=[]
    for p in pred['rows']:
        matches=[f for f in source if compatible(f,p)]
        if len(matches)>1:
            raise ValueError('AMBIGUOUS_FIXTURE_ALIAS:'+p['fixture_id'])
        f=matches[0] if matches else None
        if f:
            require_key=f['candidate_key']
            if require_key in used:raise ValueError('SOURCE_MULTI_MATCH')
            used.add(require_key)
        kickoff=p['kickoff_utc']
        source_utc=utc_from_source(f) if f else None
        delta=None
        if source_utc:
            delta=abs((old.parse_utc(kickoff)-old.parse_utc(source_utc)).total_seconds())//60
        is_timed_conflict=(delta is not None and delta>20)
        kind=('TIME_CONFLICT' if f and is_timed_conflict else
              'MATCHED' if f else 'CAPTURE_ONLY')
        item={'match_id':p['fixture_id'],'source_id':f['candidate_key'] if f else None,
              'league_code':p['league_code'],'league_name':p['league_name'],
              'home':p['home'],'away':p['away'],'kickoff_utc_saved':kickoff,
              'kickoff_utc_source':source_utc,'source_calendar_kind':f.get('calendar_kind') if f else None,
              'time_delta_minutes':int(delta) if delta is not None else None,
              'match_status':kind,'has_saved_forecast':True,'source_fixture':dict(f) if f else None}
        items.append(item)
        saved[p['fixture_id']]=item
    for f in source:
        if f['candidate_key'] in used:continue
        code=f.get('league')
        if code not in set(old.CODES)|set(old.CODES.values())|{'at.2'}:continue
        ident=hashlib.sha256(old.jbytes({'season':f.get('season'),'source_id':f['candidate_key'],
                         'league':code,'home':f.get('home'),'away':f.get('away')})).hexdigest()
        items.append({'match_id':'r41:source:'+ident,'source_id':f['candidate_key'],
                      'league_code':code,'league_name':old.APPROVED_LEAGUE_NAMES.get(code) or
                         next((v for k,v in old.APPROVED_LEAGUE_NAMES.items() if old.CODES.get(k)==code),
                              'Austrian 2. Liga' if code=='at.2' else code),
                      'home':f.get('home'),'away':f.get('away'),
                      'kickoff_utc_saved':None,'kickoff_utc_source':utc_from_source(f),
                      'source_calendar_kind':f.get('calendar_kind'),
                      'time_delta_minutes':None,'match_status':'SOURCE_ONLY',
                      'has_saved_forecast':False,'source_fixture':dict(f)})
    items.sort(key=lambda x:(x['kickoff_utc_saved'] or x['kickoff_utc_source'] or '',x['league_name'],x['home']))
    return items


def overlay_home(state, items):
    """Enrich only API data. The R41 HTML, JS, CSS and source stay byte-identical."""
    out=dict(state)
    fixtures=[dict(f) for f in (state.get('fixtures') or [])]
    idx={f.get('candidate_key'):i for i,f in enumerate(fixtures)}
    forecasts=u.validated_forecast()['rows']
    predicted={p.get('fixture_id'):dict(p) for p in (state.get('model_predictions') or [])}
    by_id={p['fixture_id']:p for p in forecasts}
    for row in items:
        if not row['has_saved_forecast']:continue
        p=by_id[row['match_id']]
        src_id=row['source_id']
        if src_id is not None:
            f=fixtures[idx[src_id]]
            # A source-provided UTC/offset remains authoritative. A *reference-only*
            # local clock is replaced by the UTC stored with the pre-kickoff capture,
            # but still clearly shown as reference, not a trusted kickoff.
            if f.get('calendar_kind')=='LOCAL_ASSUMPTION':
                local=old.parse_utc(p['kickoff_utc']).astimezone(old.ICT)
                f.update(calendar_date_ict=local.date().isoformat(),calendar_time_ict=local.strftime('%H:%M:%S'),
                    calendar_kickoff_utc=p['kickoff_utc'],
                    calendar_note='QA 23W: thời điểm trong dự báo đã lưu, khác với giờ tham khảo từ nguồn lịch; chưa xác minh độc lập',
                    calendar_zone='Kho dự báo 23U (giờ đang cần đối chiếu)')
            key=src_id
        else:
            key='QA_SAVED_'+p['fixture_id']
            local=old.parse_utc(p['kickoff_utc']).astimezone(old.ICT)
            f={'candidate_key':key,'season':p['season'],'league':p['league_code'],
               'date':local.date().isoformat(),'home':p['home'],'away':p['away'],
               'calendar_date_ict':local.date().isoformat(),'calendar_time_ict':local.strftime('%H:%M:%S'),
               'calendar_kind':'LOCAL_ASSUMPTION','calendar_kickoff_utc':p['kickoff_utc'],
               'calendar_note':'Trận có dự báo lưu ở QA 23U; chưa tìm thấy trong lịch nguồn Trang chủ',
               'calendar_zone':'Kho dự báo lưu QA 23U, chưa xác nhận lịch nguồn',
               'source_provider':'qa-forecast-capture','source_time_raw':None,
               'source_ref':{'provider':'qa-forecast-capture','forecast_id':p['fixture_id']}}
            fixtures.append(f)
        predicted[key]={k:v for k,v in p.items() if k not in ('home','away','league_name','league_code')}
        predicted[key]['fixture_id']=key
    out['fixtures']=fixtures
    out['model_predictions']=list(predicted.values())
    return out


def missing_review_rows(items):
    result=[]
    for r in items:
        if r['has_saved_forecast']:continue
        basis=r['source_calendar_kind'] or 'UNKNOWN'
        result.append({'period_id':DAY,'league':r['league_name'],'home':r['home'],'away':r['away'],
                       'kickoff_utc':r['kickoff_utc_source'], 'status':'NO_PREDICTION',
                       'reason':'Có trên lịch Trang chủ nhưng CHƯA có bản dự báo lưu trước trận; giờ lịch: '+basis,
                       'score90':None,'rank':None,'correct_1x2':None,'has_prediction':False,
                       'quality':'UNKNOWN','warning_codes':[]})
    return result


def add_notes(report,items):
    """No rescore: only annotate a saved row's time/source status."""
    by_pair={(normalized(i['home']),normalized(i['away']),i['league_name']):i for i in items if i['has_saved_forecast']}
    for row in report['rows']:
        i=by_pair.get((normalized(row['home']),normalized(row['away']),row['league']))
        if i is None:continue
        if i['match_status']=='TIME_CONFLICT':
            row['reason']+=' · CẢNH BÁO: giờ Trang chủ khác giờ dự báo lưu '+str(i['time_delta_minutes'])+' phút; không tự sửa chứng cứ'
        if i['match_status']=='CAPTURE_ONLY':
            row['reason']+=' · Lịch Trang chủ chưa có trận này; giữ nguyên dự báo đã lưu'
    return report


def add_missing(report,extras,league='all',status='all',quality='all'):
    matches=[dict(x) for x in extras if (league=='all' or x['league']==league) and
              status in ('all','NO_PREDICTION') and quality in ('all','UNKNOWN')]
    report['totals']['no_prediction']+=len(matches)
    report['row_count']+=len(matches)
    merged=sorted(report['rows']+matches,key=lambda x:(x['period_id'],x.get('kickoff_utc') or '',x['league'],x['home']),reverse=True)
    report['rows']=merged
    report['leagues']=sorted(set(report['leagues'])|{x['league'] for x in extras})
    return report


def _immutable_doc(state,items):
    # Fixed schema, data-only and deterministic ordering. No score/predictions are copied.
    rows=[{k:v for k,v in i.items() if k!='source_fixture'} for i in items]
    return {'schema':'BALL20V2_FIXTURE_CATALOG_SHARED_V1','day_ict':DAY,'timezone':'Asia/Ho_Chi_Minh',
            'source_kind':state.get('source_kind'),'source_revision':state.get('revision'),
            'saved_forecast_sha256':old.sha(u.PRED/f'{DAY}.json'), 'rows':rows,
            'count':len(rows),'forecast_count':sum(i['has_saved_forecast'] for i in items),
            'missing_forecast_count':sum(not i['has_saved_forecast'] for i in items)}


def persist_catalog(state,items):
    """Audit snapshots are append-only; the latest pointer is atomically replaced."""
    doc=_immutable_doc(state,items)
    digest=hashlib.sha256(old.jbytes(doc)).hexdigest()
    DEST.mkdir(parents=True,exist_ok=True)
    history=DEST/'PHIEN_BAN';history.mkdir(exist_ok=True)
    filename=history/(digest+'.json')
    if not filename.exists():
        try:
            with filename.open('xb') as f:
                f.write(old.jbytes(doc));f.flush();os.fsync(f.fileno())
        except FileExistsError:
            # Another process may have created this digest path after exists().
            # Never point the current catalogue at an unverified concurrent write.
            if not filename.is_file() or not hmac.compare_digest(old.sha(filename),digest):
                raise ValueError('CATALOG_HISTORY_TAMPERED')
    else:
        if not hmac.compare_digest(old.sha(filename),digest):raise ValueError('CATALOG_HISTORY_TAMPERED')
    current=DEST/(DAY+'.json')
    if current.exists():
        previous=old.sha(current)
        previous_version=history/(previous+'.json')
        if not previous_version.is_file() or not hmac.compare_digest(previous,old.sha(previous_version)):
            raise ValueError('CATALOG_CURRENT_TAMPERED')
        if previous==digest:return digest
    fd,tmp=tempfile.mkstemp(prefix='.catalog-',suffix='.tmp',dir=str(DEST))
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(old.jbytes(doc));f.flush();os.fsync(f.fileno())
        os.replace(tmp,current)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    return digest
