"""Separate, in-memory capture projection. No journal, model, filesystem or admission.
V3 requires a reviewed local evidence record. No runtime switch overrides it.
"""
import copy
import threading
from candidate.transport_plan import require_capture_authorization
from automatic_update37 import CaptureScheduler, LEAGUES, status, cycle_plan

SCOPE = 'LIVE_CAPTURE_VIEW_NOT_ADMITTED'

class CaptureView:
    def __init__(self, season, *, scheduler=None, expected_leagues=None):
        if scheduler is None:
            cycle_plan(season,'0'*40)
        self.season=season
        self._lock=threading.Lock()
        self._stop=threading.Event()
        self._scheduler=scheduler or CaptureScheduler()
        self._expected_leagues=list(expected_leagues or getattr(self._scheduler,'expected_leagues',LEAGUES))
        self._batch=None
        self._state='WAIT_AUTHORIZATION'
        self._version=0
        self._thread=None

    def _set(self, state, batch):
        with self._lock:
            if self._stop.is_set() and state!='STOPPED' and state!='WORKER_FAILED_RESTART_REQUIRED':return
            if self._state!=state or self._batch!=batch:
                self._state=state;self._batch=batch;self._version+=1

    def _clear_for_denial(self):
        self._set('WAIT_AUTHORIZATION',None)

    def _authorized(self):
        if hasattr(self._scheduler,'authorized'):
            try:return self._scheduler.authorized() is True
            except Exception:return False
        try:require_capture_authorization();return True
        except PermissionError:return False

    def step(self):
        # Only the worker owns the scheduler; HTTP readers never initiate a GET.
        if not self._authorized():
            self._clear_for_denial()
            if self._scheduler._mode!='CONTROLLED_PROBE' and not hasattr(self._scheduler,'authorized'): self._scheduler=CaptureScheduler()
            # Do not reset one-shot budget on revocation.
            return
        old=self._scheduler.state
        try:
            batch=self._scheduler.tick(self.season)
            if not self._authorized() or self._scheduler.state=='WAIT_AUTHORIZATION':
                self._clear_for_denial()
                if self._scheduler._mode!='CONTROLLED_PROBE' and not hasattr(self._scheduler,'authorized'): self._scheduler=CaptureScheduler()
                return
            if batch is not None:
                if (batch['scope']!='LIVE_CAPTURE_STAGING_ONLY_NOT_ADMITTED' or batch['season']!=self.season
                    or batch['complete'] is not True or batch['admitted'] is not False or batch['official90'] is not False
                    or batch['trusted_observed_at'] is not None or [x['league'] for x in batch['leagues']]!=self._expected_leagues):
                    raise ValueError('invalid capture projection')
                self._set('COMPLETE_NOT_ADMITTED',batch)
            elif self._scheduler.state=='FAILED_NO_PARTIAL_PUBLISH':
                # Preserve a RAM snapshot only for possible confirmation of the same
                # revision; projection suppresses it until successful confirmation.
                with self._lock: previous=self._batch
                self._set('FAILED_NO_PARTIAL_PUBLISH',previous)
            elif self._scheduler.state=='UNCHANGED_NOT_ADMITTED':
                with self._lock: previous=self._batch
                self._set('UNCHANGED_NOT_ADMITTED' if previous else 'NO_BATCH',previous)
            elif old=='WAIT_AUTHORIZATION':
                self._set('NO_BATCH',None)
        except Exception:
            # Unexpected failure: shut this worker down rather than tight retry.
            self._set('WORKER_FAILED_RESTART_REQUIRED',None)
            self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            self.step()
            self._stop.wait(10)

    def start(self):
        if self._thread is not None:raise RuntimeError('already started')
        self._thread=threading.Thread(target=self._run,name='bacazo-capture-view',daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread is not None:self._thread.join(timeout=1)
        self._set('STOPPED',None)

    def projection(self, *, _owner_snapshots=False):
        # Always recheck authorization before serving any data. This is not an
        # independent claim that source rights / retention / display are granted.
        allowed=self._authorized()
        result=self._project(allowed, _owner_snapshots=_owner_snapshots)
        # Recheck after building the response; do not return a staged snapshot
        # when authorization was revoked during assembly.
        if allowed and not self._authorized():
            self._clear_for_denial()
            return self._project(False, _owner_snapshots=_owner_snapshots)
        return result

    def _project(self, allowed, *, _owner_snapshots=False):
        with self._lock:
            state=self._state if allowed or self._state=='STOPPED' else 'WAIT_AUTHORIZATION'
            batch=copy.deepcopy(self._batch) if allowed and state in ('COMPLETE_NOT_ADMITTED','UNCHANGED_NOT_ADMITTED') else None
            version=self._version
        fixtures=[]; observations=[]; sources=[]; result_candidates=[]
        if batch is not None:
            for item in batch['leagues']:
                by={f['candidate_key']:f for f in item['fixture_candidates']}
                for f in by.values():
                    # Explicit allowlist: no scores/status fields in schedule rows.
                    row={k:f[k] for k in ('candidate_key','season','league','date','home','away','source_time_raw') if k in f}
                    for optional in ('kickoff_utc','kickoff_status','schedule_state'):
                        if optional in f: row[optional]=f[optional]
                    row['source_provider']=f.get('source_provider') or item['source'].get('provider') or 'openfootball'
                    if f.get('source_ref') is not None:
                        row['source_ref']=copy.deepcopy(f['source_ref'])
                    fixtures.append(row)
                for o in item['unverified_observations']:
                    f=by[o['candidate_key']]
                    observations.append(dict(league=f['league'],date=f['date'],home=f['home'],away=f['away'],source_score=o['source_score'],state=o['state'],official90=False))
                result_candidates.extend(copy.deepcopy(item.get('result_candidates', [])))
                sources.append(dict(
                    league=item['league'],
                    provider=item['source'].get('provider','openfootball'),
                    revision=item['source'].get('revision'),
                    url=item['source'].get('url'),
                    sha256=item['source']['sha256'],
                    size=item['source'].get('size'),
                    rows=len(by),
                ))
        u=dict(self._scheduler.status() if hasattr(self._scheduler,'status') else status(),status=state,network_enabled=allowed, scheduler='PROCESS_WORKER',capture_gate='R4_CAPTURE_VIEW_ONLY' if hasattr(self._scheduler,'authorized') else ('V3_CAPTURE_VIEW_ONLY' if allowed else 'V3_CAPTURE_EVIDENCE_REQUIRED'))
        if allowed:
            u['last_error_code']=self._scheduler.last_error_code
            # Explicit finite capture step. Never expose URLs, headers or source payloads.
            u['last_error_stage']=getattr(self._scheduler,'last_error_stage',None)
            # Only bounded GitHub error metadata, never credentials/raw headers.
            u['github_http_diagnostic']=getattr(self._scheduler,'last_github_http_diagnostic',None)
        result=dict(scope=SCOPE,season=self.season,version=version,automatic_update=u,online=allowed,
                    admitted=False,official90=False,trusted_observed_at=None,received_local_utc=batch.get('received_local_utc') if batch else None,forecasts=[],metrics=None,
                    official_admission={'status':'NOT_ADMITTED','reasons':['C_SOURCE_PERSIST_NOT_VERIFIED','TRUSTED_TIME_NOT_VERIFIED','OFFICIAL_JOURNAL_CONTRACT_NOT_AVAILABLE','OFFICIAL90_NOT_VERIFIED']},
                    fixtures=fixtures,capture_observations=observations,sources=sources,
                    source_result_candidates=result_candidates,
                    source_result_candidate_summary={
                        'scope':'RAM_ONLY_NOT_ADMITTED',
                        'candidate_count':len(result_candidates),
                        'by_league':{league:sum(1 for x in result_candidates if x['league']==league) for league in self._expected_leagues},
                        'official90_verified_count':0,'b62_ingest_eligible_count':0,
                    },
                    revision=batch['revision'] if batch else None,
                    schedule_provider=batch.get('schedule_provider') if batch else None,
                    source_attribution=batch.get('attribution') if batch else None,
                    source_attribution_url=batch.get('attribution_url') if batch else None,
                    source_build_summary=copy.deepcopy(batch.get('source_build_summary')) if batch else None,
                    source_build_summary_meta=copy.deepcopy(batch.get('source_build_summary_meta')) if batch else None,
                    history_separate=True)
        # Internal use only: derive from the very same atomic capture snapshot.
        if _owner_snapshots:
            result['_extra_schedule_parts'] = batch.get('extra_schedule_parts', []) if batch else []
            result['_extra_schedule_status'] = batch.get('extra_schedule_status', {}) if batch else {}
            result['_owner_snapshots']=[dict(
                scope='STAGING_ONLY_NOT_ADMITTED',
                source_sha256=item['source']['sha256'],
                source_provider=item['source'].get('provider','openfootball'),
                source_revision=item['source'].get('revision'),
                fixture_candidates=item['fixture_candidates'],
                outcome_observations=item['unverified_observations'],
                result_candidates=copy.deepcopy(item.get('result_candidates', [])),
            ) for item in batch['leagues']] if batch else []
        return result
