"""Capture candidate, separate from synthetic, historical and official ledgers.

OpenFootball routes are public-domain JSON. OpenMatchday routes are optional,
daily CSV schedules under NON_COMMERCIAL_ONLY terms. No network without V3
capture evidence. No file writes, model writes or forecast admission.
"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import time
import threading
import re
from pathlib import Path
from datetime import datetime, timezone

from candidate.transport_plan import (
    plan, plan_open_matchday, plan_open_matchday_summary,
    fetch_revision, fetch_open_matchday_revision, acquire_live,
    require_capture_authorization,
)
from candidate.https_capture import CaptureError
from candidate.open_matchday_adapter import (
    OPEN_MATCHDAY_EXTRA_ROUTES, OPEN_MATCHDAY_ROUTES, parse_build_summary, parse_fixture_csv,
)
from vendor.openfootball_adapter import parse_snapshot
from vendor.openfootball_result_gateway import stage_result_candidates

OPENFOOTBALL_LEAGUES = ('en', 'es', 'de', 'it', 'fr', 'en.2')
OPEN_MATCHDAY_LEAGUES = tuple(OPEN_MATCHDAY_ROUTES.keys())
CONFIGURED_LEAGUES = OPENFOOTBALL_LEAGUES + OPEN_MATCHDAY_LEAGUES
UNSUPPORTED_LEAGUES = {'at.2': 'NO_VERIFIED_2026_27_FIXTURE_SOURCE'}

SOURCE_PROVIDER_BY_LEAGUE = {
    **{code: 'openfootball' for code in OPENFOOTBALL_LEAGUES},
    **{code: 'open-matchday' for code in OPEN_MATCHDAY_LEAGUES},
}
SOURCE_LICENSE_BY_LEAGUE = {
    **{code: 'PUBLIC_DOMAIN' for code in OPENFOOTBALL_LEAGUES},
    **{code: 'NON_COMMERCIAL_ONLY' for code in OPEN_MATCHDAY_LEAGUES},
}

CONFIG_PATH = Path(__file__).resolve().parent / 'data' / 'open_matchday_source_config.json'
def _load_open_matchday_config():
    try:
        obj = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
        return (
            isinstance(obj, dict)
            and obj.get('schema') == 'BALL20V2_OPEN_MATCHDAY_SOURCE_CONFIG_V1'
            and obj.get('enabled') is True
            and obj.get('noncommercial_use_acknowledged') is True
        )
    except (OSError, ValueError, TypeError):
        return False

OPEN_MATCHDAY_ENABLED = _load_open_matchday_config()
OPEN_MATCHDAY_MAX_BUILD_AGE_HOURS = 48
LEAGUES = OPENFOOTBALL_LEAGUES + (OPEN_MATCHDAY_LEAGUES if OPEN_MATCHDAY_ENABLED else ())

INTERVAL_SECONDS = 3600
FAILURE_SECONDS = 900


def _safe_capture_error_code(exc):
    """Return stable allowlisted CaptureError codes, never arbitrary exception text."""
    codes = []
    current = exc
    while current is not None and len(codes) < 3:
        if isinstance(current, CaptureError):
            code = str(current)
            if re.fullmatch(r'[A-Z0-9_]+(?::[A-Za-z0-9._-]+)?', code) and code not in codes:
                codes.append(code)
        current = current.__cause__ or current.__context__
    return ' <- '.join(codes) if codes else type(exc).__name__.upper()


def _safe_retry_delay(exc, *, wall_time=None):
    """In-process GitHub quota backoff. Never grant source/admission rights."""
    now = time.time() if wall_time is None else wall_time
    current = exc
    for _ in range(4):
        if current is None:
            break
        if isinstance(current, CaptureError):
            if str(current) == 'GITHUB_RATE_LIMIT_PRIMARY':
                reset = getattr(current, 'rate_limit_reset_epoch', None)
                if type(reset) is int and now - 60 <= reset <= now + 7200:
                    return max(FAILURE_SECONDS, min(7200, reset - now + 3))
            if str(current) == 'GITHUB_RATE_LIMIT_WAIT':
                retry = getattr(current, 'retry_after_seconds', None)
                if type(retry) is int and 0 < retry <= 7200:
                    return max(FAILURE_SECONDS, min(7200, retry + 3))
        current = current.__cause__ or current.__context__
    return FAILURE_SECONDS


def _safe_github_http_diagnostic(exc):
    """Only literal allowlisted status/header hints from the failing transport."""
    current = exc
    for _ in range(4):
        if current is None:
            break
        data = getattr(current, 'github_http_diagnostic', None)
        if isinstance(current, CaptureError) and isinstance(data, dict):
            if (set(data) == {'http_status', 'rate_limit_remaining_zero',
                              'rate_limit_reset_epoch_hint', 'retry_after_seconds_hint'}
                    and type(data['http_status']) is int and data['http_status'] in (403, 429)
                    and type(data['rate_limit_remaining_zero']) is bool
                    and (data['rate_limit_reset_epoch_hint'] is None or
                         type(data['rate_limit_reset_epoch_hint']) is int and
                         time.time() - 60 <= data['rate_limit_reset_epoch_hint'] <= time.time() + 7200)
                    and (data['retry_after_seconds_hint'] is None or
                         type(data['retry_after_seconds_hint']) is int and 0 < data['retry_after_seconds_hint'] <= 7200)):
                return dict(data)
        current = current.__cause__ or current.__context__
    return None


def status():
    return {
        'mode': 'AUTOMATIC_WHEN_AUTHORIZED',
        'status': 'WAIT_AUTHORIZATION',
        'network_enabled': False,
        'manual_toggle': False,
        'interval_candidate_seconds': INTERVAL_SECONDS,
        'leagues': list(LEAGUES),
        'configured_leagues': list(CONFIGURED_LEAGUES),
        'openfootball_leagues': list(OPENFOOTBALL_LEAGUES),
        'open_matchday_leagues': list(OPEN_MATCHDAY_LEAGUES),
        'open_matchday_enabled': OPEN_MATCHDAY_ENABLED,
        'open_matchday_license': 'NON_COMMERCIAL_ONLY',
        'open_matchday_max_build_age_hours': OPEN_MATCHDAY_MAX_BUILD_AGE_HOURS,
        'unsupported_leagues': dict(UNSUPPORTED_LEAGUES),
        'source_provider_by_league': dict(SOURCE_PROVIDER_BY_LEAGUE),
        'next_run': None,
        'last_error_stage': None,
        'capture_gate': 'V3_CAPTURE_EVIDENCE_REQUIRED',
        'admitted': False,
        'https_transport': 'V3_SCOPED_HTTPS',
        'scheduler': 'PREPARED_NOT_ACTIVATED',
    }


def cycle_plan(season, revision, open_matchday_revision=None):
    plans = [plan(season, league, revision) for league in OPENFOOTBALL_LEAGUES]
    if OPEN_MATCHDAY_ENABLED:
        # Placeholder only for local route-shape validation; never fetched.
        om_revision = open_matchday_revision or ('0' * 40)
        plans.extend(plan_open_matchday(season, league, om_revision) for league in OPEN_MATCHDAY_LEAGUES)
    return tuple(plans)


def _extra_open_matchday(summary, season, revision, acquire):
    """Best-effort independent additions, leaving the 19-league batch intact on failure."""
    counts = summary.get('supplemental_fixture_counts', {})
    status = {code: ('NO_UPCOMING_FIXTURES' if counts.get(code) == 0 else 'NO_CURRENT_SOURCE')
              for code in OPEN_MATCHDAY_EXTRA_ROUTES}

    def load(code):
        try:
            request = plan_open_matchday(season, code, revision)
            raw, meta = acquire(request)
            relative = f'data/{OPEN_MATCHDAY_EXTRA_ROUTES[code]}/fixtures_2627.csv'
            snap = parse_fixture_csv(raw, season=season, league=code, revision=revision,
                                     source_path=relative, expected_count=counts[code])
            if (meta['sha256'] != sha256(raw).hexdigest() or meta['sha256'] != snap['source_sha256']
                    or meta['revision'] != revision or meta['url'] != request.url
                    or meta.get('provider') != 'open-matchday'):
                raise ValueError('supplemental source binding')
            return code, {'league': code, 'source': meta, 'fixture_candidates': snap['fixture_candidates']}
        except (ValueError, KeyError, TypeError, OSError, RecursionError):
            return code, None

    requested = [code for code in OPEN_MATCHDAY_EXTRA_ROUTES if counts.get(code, 0) > 0]
    if not requested:
        return [], status
    parts = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for code, part in pool.map(load, requested):
            if part is None:
                status[code] = 'SOURCE_FAILED'
            elif part['fixture_candidates']:
                status[code] = 'SOURCE_READY'
                parts.append(part)
            else:
                status[code] = 'NO_UPCOMING_FIXTURES'
    return parts, status


def _stage_cycle(season, revision, acquire, *, open_matchday_revision=None, now=None, on_stage=None, include_extra=False):
    """Stage a complete provider cycle. No partial publish, model write or admission."""
    if OPEN_MATCHDAY_ENABLED and not open_matchday_revision:
        raise CaptureError('OPEN_MATCHDAY_REVISION_REQUIRED')

    summary_meta = None
    summary = None
    if OPEN_MATCHDAY_ENABLED:
        try:
            if on_stage is not None: on_stage('OPEN_MATCHDAY_SUMMARY')
            summary_plan = plan_open_matchday_summary(open_matchday_revision)
            summary_raw, summary_meta = acquire(summary_plan)
            if (
                summary_meta['sha256'] != __import__('hashlib').sha256(summary_raw).hexdigest()
                or summary_meta['revision'] != summary_plan.revision
                or summary_meta['url'] != summary_plan.url
                or summary_meta.get('provider') != 'open-matchday'
            ):
                raise ValueError('summary source binding')
            summary = parse_build_summary(
                summary_raw,
                now=now,
                max_age_hours=OPEN_MATCHDAY_MAX_BUILD_AGE_HOURS,
            )
            summary['source_revision'] = open_matchday_revision
            summary['source_url'] = summary_plan.url
        except PermissionError:
            raise
        except (ValueError, KeyError, TypeError, OSError, RecursionError) as exc:
            raise CaptureError('OPEN_MATCHDAY_SUMMARY_FAILED') from exc

    parts = []
    observed_at = now if now is not None else datetime.now(timezone.utc)
    if observed_at.utcoffset() is None:
        raise CaptureError('NAIVE_CAPTURE_OBSERVATION_TIME')
    observed_utc = observed_at.astimezone(timezone.utc).isoformat(timespec='microseconds')
    for request in cycle_plan(season, revision, open_matchday_revision):
        if on_stage is not None: on_stage('LEAGUE:' + request.league)
        try:
            raw, meta = acquire(request)
            result_candidates = []
            if request.provider == 'openfootball':
                snap = parse_snapshot(raw, season=request.season, league=request.league)
                staged_results = stage_result_candidates(
                    raw, season=request.season, league=request.league,
                    revision=request.revision, source_url=meta['url'],
                    observed_utc=observed_utc,
                )
                result_candidates = staged_results['candidates']
            elif request.provider == 'open-matchday':
                expected = summary['fixtures_by_league'][request.league]
                snap = parse_fixture_csv(
                    raw,
                    season=request.season,
                    league=request.league,
                    revision=request.revision,
                    source_path=f'data/{OPEN_MATCHDAY_ROUTES[request.league]}/fixtures_2627.csv',
                    expected_count=expected,
                )
            else:
                raise ValueError('unknown provider')

            if (
                meta['sha256'] != snap['source_sha256']
                or meta['revision'] != request.revision
                or meta['url'] != request.url
                or meta.get('provider') != request.provider
            ):
                raise ValueError('source binding')
        except PermissionError:
            raise
        except (ValueError, KeyError, TypeError, OSError, RecursionError) as exc:
            raise CaptureError('LEAGUE_FAILED:' + request.league) from exc

        parts.append({
            'league': request.league,
            'source': meta,
            'fixture_candidates': snap['fixture_candidates'],
            'unverified_observations': snap['outcome_observations'],
            'result_candidates': result_candidates,
        })

    extras, extra_status = ([], {})
    if include_extra and summary is not None:
        extras, extra_status = _extra_open_matchday(summary, season, open_matchday_revision, acquire)
    combined_revision = revision if not OPEN_MATCHDAY_ENABLED else {
        'openfootball': revision,
        'open_matchday': open_matchday_revision,
    }
    return {
        'scope': 'LIVE_CAPTURE_STAGING_ONLY_NOT_ADMITTED',
        'season': season,
        'revision': combined_revision,
        'complete': True,
        'admitted': False,
        'official90': False,
        'trusted_observed_at': None,
        'received_local_utc': observed_utc,
        'source_build_summary': summary,
        'source_build_summary_meta': summary_meta,
        'leagues': parts,
        'extra_schedule_parts': extras,
        'extra_schedule_status': extra_status,
    }


def capture_cycle(season):
    require_capture_authorization()
    cycle_plan(season, '0' * 40)
    revision = fetch_revision()
    open_matchday_revision = fetch_open_matchday_revision() if OPEN_MATCHDAY_ENABLED else None
    batch = _stage_cycle(
        season, revision, acquire_live,
        open_matchday_revision=open_matchday_revision,
    )
    require_capture_authorization()
    return batch


class CaptureScheduler:
    """Single-process periodic scheduler; not started by TEST_ONLY app."""
    def __init__(self):
        self._lock = threading.Lock()
        self._next_due = 0.0
        self._last = None
        self.state = 'WAIT_AUTHORIZATION'
        self._probe_attempted = False
        self._mode = None
        self.last_error_code = None
        self.last_error_stage = None
        self.last_github_http_diagnostic = None
        self._capture_stage = None

    def tick(self, season):
        if not self._lock.acquire(blocking=False):
            return None
        try:
            try:
                mode = require_capture_authorization()
            except PermissionError:
                self.state = 'WAIT_AUTHORIZATION'
                self.last_error_code = None
                self.last_error_stage = None
                return None

            if self._mode is not None and mode != self._mode:
                self.state = 'WAIT_AUTHORIZATION'
                return None
            self._mode = mode
            if mode == 'CONTROLLED_PROBE' and self._probe_attempted:
                return None
            if time.monotonic() < self._next_due:
                return None
            if mode == 'CONTROLLED_PROBE':
                self._probe_attempted = True

            self.last_error_code = None
            self.last_error_stage = None
            self.last_github_http_diagnostic = None
            self._capture_stage = None
            try:
                cycle_plan(season, '0' * 40)
                self._capture_stage = 'OPENFOOTBALL_REVISION'
                revision = fetch_revision()
                if OPEN_MATCHDAY_ENABLED: self._capture_stage = 'OPEN_MATCHDAY_REVISION'
                open_matchday_revision = fetch_open_matchday_revision() if OPEN_MATCHDAY_ENABLED else None
                require_capture_authorization()
                revision_key = (season, revision, open_matchday_revision)
                if self._last == revision_key:
                    self.last_error_code = None
                    self.state = 'UNCHANGED_NOT_ADMITTED'
                    self._next_due = time.monotonic() + INTERVAL_SECONDS
                    return None

                batch = _stage_cycle(
                    season, revision, acquire_live,
                    open_matchday_revision=open_matchday_revision,
                    on_stage=lambda stage: setattr(self, '_capture_stage', stage),
                    include_extra=(mode == 'OWNER_AUTO_VIEW'),
                )
                require_capture_authorization()
                self._last = None if 'SOURCE_FAILED' in batch['extra_schedule_status'].values() else revision_key
                self.last_error_code = None
                self.last_error_stage = None
                self._capture_stage = None
                self.state = 'COMPLETE_NOT_ADMITTED'
                self._next_due = time.monotonic() + INTERVAL_SECONDS
                return batch
            except PermissionError:
                self.state = 'WAIT_AUTHORIZATION'
                self.last_error_code = None
                self.last_error_stage = None
                return None
            except (ValueError, OSError, KeyError, TypeError) as exc:
                self.last_error_code = _safe_capture_error_code(exc)
                self.last_error_stage = self._capture_stage
                self.last_github_http_diagnostic = _safe_github_http_diagnostic(exc)
                self.state = 'FAILED_NO_PARTIAL_PUBLISH'
                self._next_due = time.monotonic() + _safe_retry_delay(exc)
                return None
        finally:
            self._lock.release()
