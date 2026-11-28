"""Owner calendar display only. Never supply assumptions to the model/cutoff.
Raw source date/time are retained. A bare HH:MM has no documented offset;
its league-local interpretation is an explicitly labeled reference, not proof.
"""
from pathlib import Path
from datetime import timedelta
from kickoff_time import ICT, resolve, local_to_utc, load_evidence, digest, explicit

ZONES_BY_LEAGUE = {'en':'Europe/London', 'en.2':'Europe/London', 'es':'Europe/Madrid', 'de':'Europe/Berlin', 'it':'Europe/Rome', 'fr':'Europe/Paris'}
DEFAULT_EVIDENCE=Path(__file__).resolve().parent/'KICKOFF_EVIDENCE.json'


def calendar_time(f, evidence, status=None):
    m=resolve(f,evidence)
    # Suppress canceled / postponed / unknown-status schedules; the raw time
    # may still exist but is not a current planned kickoff.
    inactive=status in {'CANCELLED_OR_ABANDONED_SOURCE','POSTPONED_OR_SUSPENDED_SOURCE','UNKNOWN_SOURCE_STATUS'}
    result={'calendar_date_ict':None,'calendar_time_ict':None,'calendar_kind':'UNKNOWN',
            'calendar_zone':None,'calendar_note':m['time_note'],'calendar_kickoff_utc':None}
    if inactive:
        result.update(calendar_kind='INACTIVE',calendar_note='Source status does not support a current kickoff')
    elif f.get('source_provider') in ('sportstatsapi', 'owner-schedule'):
        provider = f['source_provider']
        raw=f.get('kickoff_utc')
        direct=explicit(raw[:10],raw[11:]) if isinstance(raw,str) and len(raw)>11 and raw[10]=='T' else None
        if direct is None:
            result.update(calendar_kind='UNKNOWN',calendar_note=f'{provider} kickoff is null or lacks a valid explicit offset')
        else:
            vi=direct.astimezone(ICT)
            if f.get('date')!=vi.date().isoformat():
                result.update(calendar_kind='CONFLICT',calendar_note='Fixture date is not the Vietnam-local date derived from kickoff UTC')
            else:
                result.update(calendar_date_ict=vi.date().isoformat(),calendar_time_ict=vi.strftime('%H:%M:%S'),
                              calendar_kind='SOURCE_OFFSET',calendar_zone='UTC',calendar_kickoff_utc=raw,
                              calendar_note=f'{provider} explicit kickoff converted to Vietnam time (UTC+7)')
    elif m['time_status']=='CONFLICT':
        result.update(calendar_kind='CONFLICT',calendar_note=m['time_note'])
    elif m['kickoff_utc'] is not None:
        result.update(calendar_date_ict=m['kickoff_date_ict'],calendar_time_ict=m['kickoff_time_ict'],
                      calendar_kind=m['time_status'],calendar_note=m['time_note'],calendar_kickoff_utc=m['kickoff_utc'])
    elif f.get('source_provider')=='open-matchday':
        # Published OpenMatchday CSV fields do not carry per-fixture offsets.
        # Its data dictionary documents a FIXED CET (UTC+01:00) convention,
        # including summertime. This is a DISPLAY REFERENCE ONLY: it must
        # never become an authenticated kickoff_utc or affect model eligibility.
        # Require parser provenance, otherwise a mismatched/partial fixture
        # must remain UNKNOWN rather than receiving an invented clock.
        ref=f.get('source_ref')
        raw=f.get('source_time_raw')
        if (isinstance(ref,dict)
                and ref.get('provider')=='open-matchday'
                and ref.get('time_semantics')=='RAW_CET_MINUS_1_CONVENTION_UNVERIFIED'
                and ref.get('date_semantics')=='SOURCE_DOCUMENTS_UTC_DATE'
                and isinstance(raw,str)):
            utc=explicit(f['date'],raw+'+01:00')
            if utc is not None:
                # The new feeds pair UTC calendar date with the fixed CET clock.
                if ref.get('utc_day_with_fixed_cet_clock') is True and utc.date().isoformat()!=f['date']:
                    utc += timedelta(days=1)
                vi=utc.astimezone(ICT)
                result.update(calendar_date_ict=vi.date().isoformat(),
                              calendar_time_ict=vi.strftime('%H:%M:%S'),
                              calendar_kind='LOCAL_ASSUMPTION',
                              calendar_zone='CET cố định UTC+01:00 của nguồn (không phải múi giờ địa phương)',
                              calendar_note='Reference only: OpenMatchday fixed UTC+1 convention; provider warns summertime kickoffs can differ by one hour')
    elif (f.get('source_time_raw') and f.get('league') in ZONES_BY_LEAGUE
          and (f.get('league')!='en.2' or f.get('source_provider')=='openfootball')):
        zone=ZONES_BY_LEAGUE[f['league']]
        try:
            k=local_to_utc(f['date'], f['source_time_raw'], zone).astimezone(ICT)
        except (ValueError, OverflowError):
            result['calendar_note']='Invalid or ambiguous local time; explicit offset required'
        else:
            result.update(calendar_date_ict=k.date().isoformat(),calendar_time_ict=k.strftime('%H:%M:%S'),
                          calendar_kind='LOCAL_ASSUMPTION',calendar_zone=zone,
                          calendar_note='Reference only: assumes source time is local to league; source timezone not verified')
    return result


def attach_calendar(p, now, path=DEFAULT_EVIDENCE):
    ev={}; evidence_hash=None; error=None
    if path is not None:
        path=Path(path)
        if path.exists() or path.is_symlink():
            try:ev,evidence_hash=load_evidence(path,now)
            except (OSError,ValueError,TypeError,OverflowError,RecursionError):error='INVALID_OR_STALE_KICKOFF_EVIDENCE'
    statuses={(o['league'],o['date'],o['home'],o['away']):o['state'] for o in p['capture_observations']}
    counts={k:0 for k in ('SOURCE_OFFSET','SUPPLEMENTED','LOCAL_ASSUMPTION','UNKNOWN','CONFLICT','INACTIVE')}
    revisions={r['league']:r.get('revision') for r in p.get('sources',[]) if isinstance(r,dict) and 'league' in r}
    for f in p['fixtures']:
        # OpenFootball fixture source_ref lacks revision; use the same capture's league metadata.
        context=dict(f,_calendar_source_revision=revisions.get(f['league']))
        m=calendar_time(context,ev,statuses.get((f['league'],f['date'],f['home'],f['away'])))
        f.update(m);counts[m['calendar_kind']]+=1
    p['calendar_summary']=counts
    p['calendar_evidence_error']=error
    p['calendar_evidence_sha256']=evidence_hash
    # A supplement may change while the upstream source revision stays fixed.
    p['calendar_revision']=digest([evidence_hash,error,[(f['candidate_key'],f['date'],f['source_time_raw'],f['calendar_kind'],f['calendar_date_ict'],f['calendar_time_ict']) for f in p['fixtures']]])
