"""Owner-authorized source-only display. Optional isolated B6.1 storage; no official database or forecast admission."""
import hashlib, json, os
from pathlib import Path
from zipfile import ZipFile
from vendor.openfootball_adapter import parse_snapshot, MAX_BYTES
from capture_view37 import CaptureView
from automatic_update37 import (
    LEAGUES, CONFIGURED_LEAGUES, SOURCE_PROVIDER_BY_LEAGUE,
    SOURCE_LICENSE_BY_LEAGUE, UNSUPPORTED_LEAGUES, OPEN_MATCHDAY_ENABLED,
)
from datetime import datetime, timezone
import threading
from forecast_schedule_gate import eligibility
from owner_kickoff import attach_calendar, DEFAULT_EVIDENCE, ICT
from owner_schedule68 import DEFAULT_PATH as DEFAULT_OWNER_SCHEDULE, OwnerSchedule
from bacazo_scoreline import load_default_predictor
from bacazo_scoreline.engine import MODEL_ID, MODEL_VERSION
from bacazo_scoreline.history import normalize_team_name
from candidate.open_matchday_adapter import OPEN_MATCHDAY_EXTRA_ROUTES

ARCHIVE = Path(__file__).resolve().parent/'source_archive'/'JSON_NGUON.zip'
ARCHIVE_SHA='d7f51c4e16e9856103e41d5fa49a7b7d552682ac7f167e2fd2d10693f7157d16'
ARCHIVE_LEAGUES=('en','es','de','it','fr')
EXTRA_ALIASES = Path(__file__).resolve().parent/'data'/'open_matchday_team_aliases.json'


def load_extra_aliases():
    try:
        raw = json.loads(EXTRA_ALIASES.read_text(encoding='utf8'))
        return {code:{normalize_team_name(provider):history for provider,history in rows.items()}
                for code,rows in raw.items() if code in OPEN_MATCHDAY_EXTRA_ROUTES}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}

MODEL_LEAGUE_NAMES={
    'en.1':'Premier League','es.1':'La Liga','de.1':'Bundesliga','it.1':'Serie A','fr.1':'Ligue 1',
    'nl.1':'Eredivisie','pt.1':'Primeira Liga','en.2':'Championship','de.2':'2. Bundesliga','it.2':'Serie B',
    'en.3':'League One','en.4':'League Two','es.2':'Segunda División','fr.2':'Ligue 2',
    'at.1':'Austrian Bundesliga','at.2':'Austrian 2. Liga','be.1':'First Division A',
    'ch.1':'Swiss Super League','sco.1':'Scottish Premiership','tr.1':'Süper Lig',
}
SOURCE_TO_MODEL_CODE={
    'en':'en.1','es':'es.1','de':'de.1','it':'it.1','fr':'fr.1',
    'nl':'nl.1','pt':'pt.1','en.2':'en.2','de.2':'de.2','it.2':'it.2',
    'en.3':'en.3','en.4':'en.4','es.2':'es.2','fr.2':'fr.2',
    'at.1':'at.1','at.2':'at.2','be.1':'be.1','ch.1':'ch.1','sco.1':'sco.1','tr.1':'tr.1',
}

def archive_projection(season, path=ARCHIVE):
    if Path(path).stat().st_size>2*1024*1024: raise ValueError('ARCHIVE_SIZE')
    raw=Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=ARCHIVE_SHA: raise ValueError('ARCHIVE_HASH')
    from io import BytesIO
    fixtures=[];observations=[];sources=[]
    with ZipFile(BytesIO(raw)) as z:
        if len(z.namelist())!=len(set(z.namelist())): raise ValueError('ARCHIVE_DUPLICATE')
        for league in ARCHIVE_LEAGUES:
            name=f'JSON_NGUON/{season}/{league}.1.json'
            info=z.getinfo(name)
            if not 0<info.file_size<=MAX_BYTES: raise ValueError('ARCHIVE_MEMBER_SIZE')
            b=z.read(info);snap=parse_snapshot(b,season=season,league=league)
            by={f['candidate_key']:f for f in snap['fixture_candidates']}
            fixtures.extend({k:f[k] for k in ('candidate_key','season','league','date','home','away','source_time_raw')} for f in by.values())
            for o in snap['outcome_observations']:
                f=by[o['candidate_key']]
                observations.append(dict(league=league,date=f['date'],home=f['home'],away=f['away'],source_score=o['source_score'],state=o['state'],official90=False))
            sources.append(dict(league=league,revision=None,sha256=snap['source_sha256'],size=len(b),rows=len(by)))
    return dict(fixtures=fixtures,capture_observations=observations,sources=sources)

class OwnerLiveView(CaptureView):
    def __init__(self,season, *, clock=None, calendar_evidence=DEFAULT_EVIDENCE, daily_review=None, capture_scheduler=None, expected_leagues=None,
                 owner_schedule_path=DEFAULT_OWNER_SCHEDULE, predictor=None):
        super().__init__(season, scheduler=capture_scheduler, expected_leagues=expected_leagues)
        self._state="STARTING"
        self._forecast_clock=clock or (lambda:datetime.now(timezone.utc))
        self._calendar_evidence=calendar_evidence
        self._forecast_lock=threading.Lock()
        self._model_cache_key=None
        self._model_cache=None
        self._observed_score_keys=set()
        self._model_predictor=None
        self._model_history_error=None
        self._model_history_summary=None
        self._daily_review=daily_review
        self._open_matchday_aliases = load_extra_aliases()
        self._owner_schedule = OwnerSchedule(owner_schedule_path) if owner_schedule_path is not None else None
        # Explicit local QA clone only. Never active for production or B6.
        src_path=Path(__file__).resolve().parent
        qa_clone=(
            src_path.name == 'source'
            and src_path.parent.name == 'clone'
            and src_path.parent.parent.name.casefold() == 'qa_bacazo'
        )
        self._qa_same_day_analysis=(
            daily_review is None
            and os.environ.get('BALL20V2_QA_RETROSPECTIVE_DISPLAY') == '1'
            and qa_clone
        )
        # 23R: B6 QA has two completely separate projections: an unrestricted
        # *display-only* local preview and a strict worker snapshot.  Only the
        # worker snapshot is ever handed to DailyReviewCycleStore.tick().
        self._qa_b6_display_reference=(
            daily_review is not None
            and os.environ.get('BALL20V2_QA_B6_DISPLAY_PREVIEW') == '1'
            and qa_clone
        )
        self._review_thread=None
        self._review_stop=threading.Event()
        self._review_guard=threading.RLock()
        try:
            self._model_predictor=(daily_review.load_predictor() if daily_review is not None
                                   else predictor if predictor is not None else load_default_predictor(verify_sha256=True))
            self._model_history_summary=self._model_predictor.history.summary()
        except (OSError,ValueError,KeyError,TypeError):
            self._model_history_error='HISTORY_UNAVAILABLE_OR_INVALID'
            if daily_review is not None:raise
        self._archive=None;self._archive_error=None
        self._prior=None;self._prior_error=None
        if season=='2026-27':
            try:self._prior=archive_projection('2025-26')
            except (OSError,ValueError,KeyError):self._prior_error='ARCHIVE_HISTORY_UNAVAILABLE_OR_INVALID'
        try:self._archive=archive_projection(season)
        except (OSError,ValueError,KeyError):self._archive_error='ARCHIVE_UNAVAILABLE_OR_INVALID'
    def _set(self, state, batch):
        # Capture label observations when the worker receives a complete batch,
        # not only when an HTTP reader happens to request a projection.
        # RAM-only guard, not official admission or durable history.
        with self._forecast_lock:
            if batch is not None:
                self._observed_score_keys.update(
                    o['candidate_key'] for item in batch['leagues']
                    for o in item['unverified_observations'] if o['source_score'] is not None)
            super()._set(state,batch)

    def start(self):
        super().start()
        if self._daily_review is not None and hasattr(self._daily_review,'tick'):
            self._review_thread=threading.Thread(target=self._review_run,name='ball20v2-daily-review',daemon=True)
            self._review_thread.start()

    def close(self):
        self._review_stop.set()
        if self._review_thread is not None:self._review_thread.join(timeout=5)
        super().close()

    def _review_run(self):
        # Dedicated worker: does not depend on browser or block the capture scheduler.
        # Refresh existing model projection at most once a minute outside cutoff;
        # at cutoff reuse a pre-boundary projection, never create a retroactive one.
        from daily_review_cycle import boundary, GRACE, PREP_AGE, fresh
        from datetime import timedelta
        previous=None;last_full=None;last_tick=None
        while not self._review_stop.is_set():
            try:
                now=self._forecast_clock(); b=boundary(now)
                raw=super().projection(_owner_snapshots=True)
                raw['source_kind']='LIVE_CAPTURE' if raw['revision'] else 'NONE'
                cutoff=now-b<=GRACE
                until_next=(b+timedelta(days=1))-now
                near=until_next<=PREP_AGE
                # Do not start a long transaction in the final seconds before lock.
                if timedelta(0)<until_next<=timedelta(seconds=15):continue
                if previous and not cutoff and not near and last_tick and now-last_tick<timedelta(seconds=60) and raw['revision']==previous['revision'] and fresh(raw,now):continue
                if not fresh(raw,now):
                    p=raw;previous=None;last_full=None
                elif cutoff:
                    # Same raw batch + calendar revision; do not insert predictions
                    # generated after cutoff as if they were available beforehand.
                    p=raw
                    if previous and previous['revision']==raw['revision']:
                        p=dict(previous,automatic_update=raw['automatic_update'],received_local_utc=raw['received_local_utc'],source_build_summary=raw['source_build_summary'],online=raw['online'])
                    p=dict(p,model_predictions=[])
                elif previous is None or raw['revision']!=previous['revision'] or last_full is None or now-last_full>=timedelta(seconds=60):
                    with self._review_guard:p=self._decorate_projection(raw,b6_worker=True)
                    previous=p;last_full=self._forecast_clock()
                else:
                    p=dict(previous,automatic_update=raw['automatic_update'],received_local_utc=raw['received_local_utc'],source_build_summary=raw['source_build_summary'],online=raw['online'])
                    # Only persist outputs newly computed/observed this pass.
                    p=dict(p,model_predictions=[])
                if self._review_stop.is_set() or not self._authorized():continue
                with self._review_guard:
                    # Verify capture still refers to the same complete snapshot just
                    # before commit; a failed/replaced batch invalidates the write.
                    def commit_clock():
                        if self._review_stop.is_set() or not self._authorized():raise PermissionError('B62_STOPPED_OR_DENIED')
                        with self._lock:
                            if self._version!=raw['version']:raise ValueError('B62_CAPTURE_CHANGED_DURING_WRITE')
                        return self._forecast_clock()
                    predictor=self._daily_review.tick(p,self._forecast_clock(),commit_clock=commit_clock)
                    last_tick=self._forecast_clock()
                    if predictor is not None:
                        with self._forecast_lock:
                            self._model_predictor=predictor
                            self._model_history_summary=predictor.history.summary()
                            self._model_cache_key=None
                        previous=None;last_full=None
            except Exception as exc:
                self._daily_review.last_error=(str(exc) if isinstance(exc,(ValueError,PermissionError)) and str(exc).startswith('B62_') and str(exc).replace('_','').isalnum() else type(exc).__name__)
                self._daily_review.prepared=None
                previous=None;last_full=None
            finally:self._review_stop.wait(10)

    def projection(self):
        with self._review_guard:
            p=self._decorate_projection(super().projection(_owner_snapshots=True))
            if p['online'] and not self._authorized():
                self._clear_for_denial()
                return self._decorate_projection(self._project(False, _owner_snapshots=True))
            return p

    def _decorate_projection(self,p,*,b6_worker=False):
        snapshots=p.pop('_owner_snapshots');p['owner_live_view']=True
        extra_parts=p.pop('_extra_schedule_parts', [])
        extra_status=p.pop('_extra_schedule_status', {})
        p['automatic_update'].update(mode='OWNER_AUTO_VIEW',capture_gate='OWNER_VIEW_ONLY')
        p['source_kind']='LIVE_CAPTURE' if p['revision'] else 'NONE'
        if self._daily_review is not None:
            p['daily_review_storage']=self._daily_review.status() if p['online'] else {'status':'WAIT_AUTHORIZATION','official':False}
        if p['online'] and p['automatic_update']['status'] != 'STOPPED' and not p['revision'] and self._archive:
            import copy
            p.update(copy.deepcopy(self._archive));p['source_kind']='OWNER_ARCHIVE_SNAPSHOT'
        p['archive_error']=self._archive_error
        if self._daily_review is None and p['online'] and p['automatic_update']['status']!='STOPPED':
            self._attach_extra_schedules(p,snapshots,extra_parts,extra_status)
        # Prior season is a fixed Owner snapshot. Current season is replaced as a
        # complete batch by the existing worker; never merge old/current revisions.
        # Only unverified source scores are used for contextual history, not M0b.
        p['team_history']=[]
        p['history_seasons']=[]
        p['history_error']=self._prior_error
        if p['online'] and p['automatic_update']['status']!='STOPPED':
            batches=[]
            if self._prior is not None:batches.append(('2025-26','OWNER_ARCHIVE_SNAPSHOT',self._prior))
            if p['source_kind']!='NONE':batches.append((self.season,p['source_kind'],p))
            for season,kind,batch in batches:
                hashes={r['league']:r['sha256'] for r in batch['sources']}
                rows=[dict(o,season=season,source_kind=kind,source_sha256=hashes[o['league']])
                      for o in batch['capture_observations']
                      if o['state']=='SCORE_SOURCE_UNVERIFIED' and o['source_score'] is not None]
                p['team_history'].extend(rows)
                p['history_seasons'].append(dict(season=season,source_kind=kind,fixtures=len(batch['fixtures']),scores=len(rows)))
        p['official_admission']['reasons']=['C_SOURCE_PERSIST_NOT_VERIFIED','TRUSTED_TIME_NOT_VERIFIED','OFFICIAL_JOURNAL_CONTRACT_NOT_AVAILABLE','OFFICIAL90_NOT_VERIFIED']
        # Resolve schedule provenance BEFORE the QA-only forecast time gate.
        # This does not alter source fixtures, model features or model formula.
        attach_calendar(p,self._forecast_clock(),self._calendar_evidence)
        if self._daily_review is not None and hasattr(self._daily_review, 'root'):
            # Explicit B6 QA store only: reviewed exact kickoff may enable a
            # genuinely pre-match model snapshot. No change to SCORELINE-01.
            from qa_review_kickoff_bridge_23P import attach_reviewed_kickoffs
            attach_reviewed_kickoffs(p,self._daily_review.root,self._forecast_clock())
        self._attach_unified_predictions(p,snapshots,b6_worker=b6_worker)
        return p

    def _attach_extra_schedules(self, p, snapshots, remote, statuses):
        clock = self._forecast_clock()
        history = self._model_predictor.history if self._model_predictor else None
        remote = [part for part in remote if history and part['league'] in history.league_names]
        covered = {SOURCE_TO_MODEL_CODE.get(row['league'], row['league']) for row in p['sources']} if p['revision'] else set()
        covered.update(part['league'] for part in remote)
        local, local_status = ([], 'NOT_CONFIGURED')
        if self._owner_schedule and self._model_predictor:
            local, local_status = self._owner_schedule.parts(clock, self._model_predictor.history, covered)
        p['extra_schedule_status'] = statuses
        p['owner_schedule_status'] = local_status
        if local and not p['revision']:
            # A user-supplied current fixture list is separate from the old archive.
            p.update(source_kind='OWNER_SCHEDULE', fixtures=[], sources=[], capture_observations=[])
            p['revision'] = {'owner_schedule': local[0]['source']['revision']}
        for part in remote + local:
            league, meta = part['league'], part['source']
            fixtures = part['fixture_candidates']
            p['fixtures'].extend(fixtures)
            p['sources'].append({'league': league, 'provider': meta['provider'], 'revision': meta['revision'],
                                 'url': meta['url'], 'sha256': meta['sha256'], 'size': meta['size'], 'rows': len(fixtures)})
            snapshots.append({'source_sha256': meta['sha256'], 'outcome_observations': []})
        p['extra_feed_codes'] = [part['league'] for part in remote + local]
        configured = p['automatic_update'].get('configured_leagues')
        if isinstance(configured, list) and (statuses or local):
            p['automatic_update']['configured_leagues'] = list(dict.fromkeys(configured + list(statuses) +
                                                                            [part['league'] for part in local]))

    def _attach_unified_predictions(self,p,snapshots,*,b6_worker=False):
        """Use the unified scoreline formula for Owner Live previews."""
        predictor=self._model_predictor
        summary=self._model_history_summary or {}
        league_stats={row.get('league_code'):row for row in summary.get('leagues',[])}
        league_names={**MODEL_LEAGUE_NAMES, **{code: stat['league_name'] for code, stat in league_stats.items()
                                             if code not in MODEL_LEAGUE_NAMES}}
        configured_codes={SOURCE_TO_MODEL_CODE.get(key,key) for key in CONFIGURED_LEAGUES}
        configured_codes.intersection_update(league_names)
        active_codes={SOURCE_TO_MODEL_CODE.get(key,key) for key in LEAGUES}
        active_codes.intersection_update(league_names)
        provider_by_model={
            SOURCE_TO_MODEL_CODE.get(key,key):SOURCE_PROVIDER_BY_LEAGUE[key]
            for key in CONFIGURED_LEAGUES if key in SOURCE_PROVIDER_BY_LEAGUE
        }
        # When an injected R4 batch is active, its actual source list is the
        # authority for displayed 18-league coverage; never label it as legacy.
        live_sources=p.get('sources') or []
        if p.get('source_kind')=='LIVE_CAPTURE' and any(x.get('provider')=='sportstatsapi' for x in live_sources):
            active_codes={SOURCE_TO_MODEL_CODE.get(x['league'],x['league']) for x in live_sources}
            active_codes.intersection_update(league_names)
            configured_codes=set(active_codes)
            provider_by_model={SOURCE_TO_MODEL_CODE.get(x['league'],x['league']):x.get('provider') for x in live_sources}
        main_configured_count=len(configured_codes)
        main_active_count=len(active_codes)
        extras=set(p.get('extra_feed_codes', ())).intersection(league_names)
        extra_status=p.get('extra_schedule_status', {})
        configured_codes.update(extras | set(extra_status).intersection(league_names))
        active_codes.update(extras)
        provider_by_model.update({row['league']:row['provider'] for row in live_sources if row['league'] in extras})
        license_by_model={
            SOURCE_TO_MODEL_CODE.get(key,key):SOURCE_LICENSE_BY_LEAGUE[key]
            for key in CONFIGURED_LEAGUES if key in SOURCE_LICENSE_BY_LEAGUE
        }
        sportstatsapi_primary=bool(p.get('source_kind')=='LIVE_CAPTURE' and any(x.get('provider')=='sportstatsapi' for x in live_sources))
        capture_authorized=bool((p.get('automatic_update') or {}).get('network_enabled'))

        # Keep legacy response keys empty for older clients; neither old formula executes.
        p['forecasts']=[]
        p['forecast_errors']={}
        p['forecast_status']='REPLACED_BY_BACAZO_SCORELINE_20'
        p['forecast_revision']=None
        p['scoreline_predictions']=[]
        p['scoreline_errors']={}
        p['scoreline_status']='REPLACED_BY_BACAZO_SCORELINE_20'
        p['scoreline_revision']=None

        p['model_predictions']=[]
        p['model_errors']={}
        p['model_status']='WAIT_LIVE_SOURCE'
        p['model_revision']=None
        archive_hashes=summary.get('archive_hashes',{})
        p['model_history_sha256']=hashlib.sha256(
            json.dumps(archive_hashes,sort_keys=True,separators=(',',':')).encode()
        ).hexdigest() if archive_hashes else None
        p['model_history_quality']={
            'league_count':summary.get('league_count',0),
            'valid_match_count':summary.get('valid_match_count',0),
            'expansion_status':summary.get('expansion_status','NOT_CONFIGURED'),
            'conflicting_fixture_count':summary.get('conflicting_fixture_count',0),
            'rejected_rows':sum(int(row.get('rejected_rows',0)) for row in summary.get('leagues',[])),
            'archive_hashes':archive_hashes,
            'source_revisions':summary.get('source_revisions',{}),
        }
        coverage={}
        for code,name in league_names.items():
            stat=league_stats.get(code,{})
            provider=provider_by_model.get(code)
            configured=code in configured_codes
            feed=code in active_codes
            if predictor is None:
                status='HISTORY_UNAVAILABLE'
                feed_status='HISTORY_UNAVAILABLE'
            elif stat.get('competition_kind')=='national_tournament':
                status='NO_CURRENT_SOURCE'
                feed_status='UNVERIFIED_REGULATION_SCORE_OR_VENUE'
            elif sportstatsapi_primary and code=='es.2':
                status='NO_CURRENT_SOURCE'
                feed_status='DEFERRED_MAPPING_PENDING_OWNER_DECISION'
            elif code in UNSUPPORTED_LEAGUES:
                status='NO_CURRENT_SOURCE'
                feed_status=UNSUPPORTED_LEAGUES[code]
            elif code in extra_status and not feed:
                status=extra_status[code] if extra_status[code]=='NO_UPCOMING_FIXTURES' else 'NO_CURRENT_SOURCE'
                feed_status=extra_status[code]
            elif not configured:
                status='NO_CURRENT_SOURCE'
                feed_status='NO_VERIFIED_CURRENT_SEASON_ROUTE'
            elif not feed:
                status='FEED_CONFIGURED_NOT_ACTIVE'
                feed_status=(
                    'NON_COMMERCIAL_ACK_REQUIRED'
                    if provider=='open-matchday' and not OPEN_MATCHDAY_ENABLED
                    else 'FEED_NOT_ENABLED'
                )
            elif not capture_authorized:
                status='WAIT_CAPTURE_AUTHORIZATION'
                feed_status='V3_CAPTURE_EVIDENCE_REQUIRED'
            else:
                status='WAIT_LIVE_SOURCE'
                feed_status='ROUTE_ENABLED'
            coverage[code]={
                'name':name,
                'history_matches':int(stat.get('valid_matches',0)),
                'first_result_date':stat.get('first_result_date'),
                'last_result_date':stat.get('last_result_date'),
                'live_fixture_feed':feed,
                'feed_configured':configured,
                'provider':provider,
                'license_class':('SPORTSTATSAPI_R2_FACTUAL_RECORDS' if provider=='sportstatsapi' else license_by_model.get(code)),
                'feed_status':feed_status,
                'upcoming_fixtures':0,
                'predicted_fixtures':0,
                'status':status,
            }
        p['model_league_coverage']=coverage
        p['model_live_feed_count']=main_active_count
        p['model_expanded_feed_count']=len(active_codes)
        p['model_expanded_configured_count']=len(configured_codes)
        p['model_live_feed_configured_count']=main_configured_count
        p['model_live_feed_pending_count']=main_configured_count-main_active_count
        p['model_live_feed_missing_count']=len(UNSUPPORTED_LEAGUES)+(1 if sportstatsapi_primary else 0)
        p['model_open_matchday_enabled']=False if sportstatsapi_primary else OPEN_MATCHDAY_ENABLED
        p['model_live_feed_network_authorized']=capture_authorized
        p['model_league_count']=len(league_names)
        p['model_id']=MODEL_ID
        p['model_version']=MODEL_VERSION

        if predictor is None:
            p['model_status']='HISTORY_UNAVAILABLE'
            p['model_errors']={'history':self._model_history_error or 'HISTORY_UNAVAILABLE_OR_INVALID'}
            return
        # Archive fixtures are not treated as a current live schedule.
        if p.get('source_kind') not in ('LIVE_CAPTURE', 'OWNER_SCHEDULE') or not snapshots:
            p['model_status']='WAIT_LIVE_SOURCE'
            return

        now=self._forecast_clock()
        # Browser-only preview is never used by B6 persistence.  Worker calls
        # always use the strict time gate; clone-bound launch opt-in only.
        display_only=self._qa_b6_display_reference and not b6_worker
        allow_reference=(self._daily_review is None or display_only)
        allow_same_day=(self._qa_same_day_analysis or display_only)
        with self._forecast_lock:
            for snap in snapshots:
                self._observed_score_keys.update(
                    row['candidate_key'] for row in snap['outcome_observations']
                    if row['source_score'] is not None
                )
            key=(
                p.get('revision'),
                tuple(snap.get('source_sha256') for snap in snapshots),
                p['model_history_sha256'],
                now.isoformat()[:16],
                p.get('calendar_revision'),
                allow_reference, allow_same_day,
                tuple(sorted(self._observed_score_keys)),
            )
            if key!=self._model_cache_key:
                rows=[]
                errors={}
                upcoming_by_code={code:0 for code in league_names}
                predicted_by_code={code:0 for code in league_names}
                for fixture in p.get('fixtures') or []:
                    fixture_id=fixture.get('candidate_key')
                    if not fixture_id or fixture_id in self._observed_score_keys:
                        continue
                    try:
                        gate,time_basis=eligibility(fixture,now,allow_reference=allow_reference,
                                                 allow_qa_same_day_analysis=allow_same_day)
                        if gate not in ('upcoming','qa_analysis'):
                            continue
                    except (KeyError,TypeError,ValueError):
                        errors[fixture_id]='INVALID_FIXTURE_ELIGIBILITY'
                        continue
                    source_code=fixture.get('league')
                    code=SOURCE_TO_MODEL_CODE.get(source_code,source_code if source_code in league_names else None)
                    if code is None:
                        errors[fixture_id]='UNSUPPORTED_LEAGUE'
                        continue
                    if gate=='upcoming':upcoming_by_code[code]+=1
                    try:
                        home,away=fixture.get('home'),fixture.get('away')
                        model_home,model_away=home,away
                        aliases=self._open_matchday_aliases.get(code)
                        if aliases and fixture.get('source_provider')=='open-matchday':
                            model_home=aliases.get(normalize_team_name(home),home)
                            model_away=aliases.get(normalize_team_name(away),away)
                        prediction=predictor.predict(
                            league_code=code,
                            home_team=model_home,
                            away_team=model_away,
                            fixture_date=fixture.get('date'),
                            as_of_date=now.astimezone(ICT).date(),
                        )
                    except (ValueError,TypeError,KeyError):
                        errors[fixture_id]='INVALID_FIXTURE'
                        continue
                    if prediction.get('status')=='PREVIEW_ONLY':
                        if (home,away)!=(model_home,model_away):
                            prediction['data_quality']['model_team_names']={'home':model_home,'away':model_away}
                            prediction['fixture'].update(home_team=home,away_team=away)
                        prediction['fixture_id']=fixture_id
                        prediction['source_kind']='OWNER_SCHEDULE' if fixture.get('source_provider')=='owner-schedule' else 'LIVE_CAPTURE'
                        prediction['source_revision']=p.get('revision')
                        prediction['source_provider']=fixture.get('source_provider') or 'openfootball'
                        prediction['source_ref']=fixture.get('source_ref')
                        prediction['official']=False
                        if time_basis in ('UNVERIFIED_REFERENCE_QA_ONLY','SUPPLEMENTED_OFFSET_PREVIEW',
                                          'RETROSPECTIVE_QA_ONLY','NEAR_KICKOFF_QA_ANALYSIS_ONLY'):
                            prediction['forecast_time_basis']=time_basis
                            prediction['forecast_clock_utc']=now.astimezone(timezone.utc).isoformat()
                        if gate=='qa_analysis':
                            prediction['qa_analysis_scope']='SAME_DAY_STATISTICAL_ANALYSIS_NOT_PREMATCH'
                            prediction['b6_admissible']=False
                            prediction['prematch_forecast']=False
                        rows.append(prediction)
                        if gate=='upcoming':predicted_by_code[code]+=1
                    else:
                        warnings=(prediction.get('data_quality') or {}).get('warnings') or []
                        errors[fixture_id]=warnings[0].get('code','NO_PREDICTION') if warnings else 'NO_PREDICTION'

                for code,item in coverage.items():
                    upcoming=upcoming_by_code[code]
                    predicted=predicted_by_code[code]
                    if not item['live_fixture_feed'] and code in extra_status:
                        status='NO_UPCOMING_FIXTURES' if extra_status[code]=='NO_UPCOMING_FIXTURES' else 'NO_CURRENT_SOURCE'
                    elif not item['feed_configured']:
                        status='NO_CURRENT_SOURCE'
                    elif not item['live_fixture_feed']:
                        status='FEED_CONFIGURED_NOT_ACTIVE'
                    elif not capture_authorized:
                        status='WAIT_CAPTURE_AUTHORIZATION'
                    elif upcoming==0:
                        status='NO_UPCOMING_FIXTURES'
                    elif predicted==upcoming:
                        status='READY'
                    else:
                        status='PARTIAL_OR_ERROR'
                    item['upcoming_fixtures']=upcoming
                    item['predicted_fixtures']=predicted
                    item['status']=status
                self._model_cache_key=key
                self._model_cache=(rows,errors,coverage)

            rows,errors,coverage=self._model_cache
            allowed=set()
            for fixture in p.get('fixtures') or []:
                fixture_id=fixture.get('candidate_key')
                if not fixture_id or fixture_id in self._observed_score_keys:
                    continue
                try:
                    if eligibility(fixture,now,allow_reference=allow_reference,
                                                 allow_qa_same_day_analysis=allow_same_day)[0] in ('upcoming','qa_analysis'):
                        allowed.add(fixture_id)
                except (KeyError,TypeError,ValueError):
                    continue
            p['model_predictions']=[dict(row) for row in rows if row.get('fixture_id') in allowed]
            p['model_qa_same_day_analysis_count']=sum(
                row.get('qa_analysis_scope')=='SAME_DAY_STATISTICAL_ANALYSIS_NOT_PREMATCH'
                for row in p['model_predictions'])
            p['model_errors']={key:value for key,value in errors.items() if key in allowed or key=='history'}
            p['model_league_coverage']={key:dict(value) for key,value in coverage.items()}
            p['model_status']=(
                'PARTIAL_OR_ERROR' if p['model_errors'] else
                'READY' if p['model_predictions'] else 'NO_ELIGIBLE_FIXTURES'
            )
            p['model_revision']=hashlib.sha256(json.dumps(
                [p.get('revision'),p['model_status'],p['model_predictions'],p['model_errors'],coverage],
                sort_keys=True,ensure_ascii=False
            ).encode()).hexdigest()
