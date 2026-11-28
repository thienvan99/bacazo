"""Pinned transport contract and HTTPS implementation, guarded by Owner V3 and machine evidence.
No network on import; capture and admission remain separately unauthorized.
"""
from dataclasses import dataclass
from hashlib import sha256
import os
import re
from candidate.source_ingress import route_for, routes_for_season
from vendor.openfootball_adapter import MAX_BYTES
from candidate.open_matchday_adapter import OPEN_MATCHDAY_FIXTURE_ROUTES, OPEN_MATCHDAY_ROUTES

HOST = 'raw.githubusercontent.com'
REPOSITORY = 'openfootball/football.json'

@dataclass(frozen=True)
class RequestPlan:
    season: str
    league: str
    revision: str
    url: str
    expected_sha256: str | None
    max_bytes: int = MAX_BYTES
    method: str = 'GET'
    timeout_seconds: int = 15
    redirects: bool = False
    retries: int = 0
    provider: str = 'openfootball'
    dataset: str = 'snapshot'


def plan(season, league, revision, expected_sha256=None):
    if season not in ('2025-26','2026-27'): raise ValueError('season not authorized for V1')
    route = route_for(season, league)
    if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{40}', revision):
        raise ValueError('immutable commit required; branch not a pin')
    if expected_sha256 is not None and (not isinstance(expected_sha256,str) or not re.fullmatch(r'[a-f0-9]{64}', expected_sha256)):
        raise ValueError('invalid expected digest')
    return RequestPlan(season, league, revision,
        f'https://{HOST}/{REPOSITORY}/{revision}/{route.relative_path}', expected_sha256, provider='openfootball')


OPEN_MATCHDAY_REPOSITORY = 'oladeeayo/open-matchday'


def plan_open_matchday(season, league, revision, expected_sha256=None):
    if season != '2026-27':
        raise ValueError('OpenMatchday route only supports 2026-27')
    if league not in OPEN_MATCHDAY_FIXTURE_ROUTES:
        raise ValueError('OpenMatchday league not configured')
    if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{40}', revision):
        raise ValueError('immutable OpenMatchday commit required')
    if expected_sha256 is not None and (not isinstance(expected_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_sha256)):
        raise ValueError('invalid expected digest')
    folder = OPEN_MATCHDAY_FIXTURE_ROUTES[league]
    relative = f'data/{folder}/fixtures_2627.csv'
    return RequestPlan(
        season, league, revision,
        f'https://{HOST}/{OPEN_MATCHDAY_REPOSITORY}/{revision}/{relative}',
        expected_sha256, max_bytes=MAX_BYTES, provider='open-matchday', dataset='fixtures'
    )


def plan_open_matchday_results(season, league, revision, expected_sha256=None):
    if season != '2026-27':
        raise ValueError('OpenMatchday route only supports 2026-27')
    if league not in OPEN_MATCHDAY_ROUTES:
        raise ValueError('OpenMatchday league not configured')
    if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{40}', revision):
        raise ValueError('immutable OpenMatchday commit required')
    if expected_sha256 is not None and (not isinstance(expected_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_sha256)):
        raise ValueError('invalid expected digest')
    folder = OPEN_MATCHDAY_ROUTES[league]
    relative = f'data/{folder}/results_2627.csv'
    return RequestPlan(
        season, league, revision,
        f'https://{HOST}/{OPEN_MATCHDAY_REPOSITORY}/{revision}/{relative}',
        expected_sha256, max_bytes=MAX_BYTES, provider='open-matchday', dataset='results'
    )


def plan_open_matchday_summary(revision, expected_sha256=None):
    if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{40}', revision):
        raise ValueError('immutable OpenMatchday commit required')
    if expected_sha256 is not None and (not isinstance(expected_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_sha256)):
        raise ValueError('invalid expected digest')
    return RequestPlan(
        '2026-27', '__summary__', revision,
        f'https://{HOST}/{OPEN_MATCHDAY_REPOSITORY}/{revision}/build_summary.json',
        expected_sha256, max_bytes=MAX_BYTES, provider='open-matchday', dataset='summary'
    )


def _expected_plan(p):
    if p.provider == 'openfootball':
        return plan(p.season, p.league, p.revision, p.expected_sha256)
    if p.provider == 'open-matchday':
        if p.dataset == 'summary' and p.league == '__summary__':
            return plan_open_matchday_summary(p.revision, p.expected_sha256)
        if p.dataset == 'fixtures':
            return plan_open_matchday(p.season, p.league, p.revision, p.expected_sha256)
        if p.dataset == 'results':
            return plan_open_matchday_results(p.season, p.league, p.revision, p.expected_sha256)
        raise ValueError('unknown OpenMatchday dataset')
    raise ValueError('unknown provider')


def validate_response(p, *, status, url, content_type, content_encoding, raw):
    """Pure response validator, not proof of TLS, origin, rights, or trusted time."""
    if p != _expected_plan(p):
        raise ValueError('modified plan')
    if status != 200 or url != p.url:
        raise ValueError('non-200 or redirect')
    if content_type.split(';',1)[0].strip().lower() not in ('application/json','text/plain','application/octet-stream'):
        raise ValueError('unexpected content type')
    if content_encoding.strip().lower() not in ('','identity'):
        raise ValueError('unexpected content encoding')
    if type(raw) is not bytes or not 0 < len(raw) <= p.max_bytes:
        raise ValueError('byte budget')
    digest = sha256(raw).hexdigest()
    if p.expected_sha256 is not None and digest != p.expected_sha256:
        raise ValueError('digest mismatch')
    return {'scope':'UNTRUSTED_RESPONSE_CHECK_ONLY', 'url':url,'revision':p.revision,'provider':p.provider,
            'sha256':digest,'size':len(raw),'trusted_observed_at':None,'receipt':None,
            'admitted':False}


def require_capture_authorization():
    from candidate.capture_authority_v3 import require_session
    return require_session()


def _fetch_github_head_revision(repository: str, *, response_limit: int = 64 * 1024) -> str:
    """Read only the Git ref object, avoiding the large commit-files payload.

    The endpoint returns the immutable commit SHA without embedding every file
    diff in the commit response. The small response limit remains enforced.
    """
    require_capture_authorization()
    import json
    from vendor.openfootball_adapter import unique_object, bad_constant
    from candidate.https_capture import get, CaptureError
    if repository not in ('openfootball/football.json', 'oladeeayo/open-matchday'):
        raise CaptureError('REVISION_REPOSITORY_NOT_ALLOWED')
    # Explicit QA-only alternative for the public Git ref on a GitHub REST
    # quota failure. No API GET is attempted in this opt-in mode.
    transport = os.environ.get('BALL20V2_QA_REVISION_TRANSPORT', '')
    if transport == 'git_https':
        from candidate.revision_git_https import fetch_git_https_revision
        return fetch_git_https_revision(repository)
    if transport:
        raise CaptureError('QA_REVISION_TRANSPORT_INVALID')
    url = f'https://api.github.com/repos/{repository}/git/ref/heads/master'
    response = get(url, response_limit, timeout=15)
    require_capture_authorization()
    try:
        if response.content_type.split(';', 1)[0].strip().lower() != 'application/json':
            raise ValueError()
        doc = json.loads(
            response.raw.decode('utf-8'),
            object_pairs_hook=unique_object,
            parse_constant=bad_constant,
        )
        obj = doc.get('object') if isinstance(doc, dict) else None
        rev = obj.get('sha') if isinstance(obj, dict) else None
        object_type = obj.get('type') if isinstance(obj, dict) else None
        if object_type != 'commit' or type(rev) is not str or not re.fullmatch(r'[a-f0-9]{40}', rev):
            raise ValueError()
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError) as exc:
        raise CaptureError('INVALID_REVISION') from exc
    require_capture_authorization()
    return rev


def fetch_revision():
    return _fetch_github_head_revision('openfootball/football.json')


def acquire_live(p):
    require_capture_authorization()
    from candidate.https_capture import get
    if type(p) is not RequestPlan or p != _expected_plan(p):
        raise ValueError('modified plan')
    r=get(p.url,p.max_bytes,p.timeout_seconds)
    require_capture_authorization()
    meta=validate_response(p,status=r.status,url=r.url,content_type=r.content_type,
                           content_encoding=r.content_encoding,raw=r.raw)
    require_capture_authorization()
    # Memory only, not persisted, no invented trusted time or receipt.
    return r.raw,meta


def fetch_open_matchday_revision():
    """Fetch the immutable OpenMatchday master commit SHA via its Git ref."""
    from candidate.https_capture import CaptureError
    try:
        return _fetch_github_head_revision('oladeeayo/open-matchday')
    except CaptureError as exc:
        if str(exc) == 'INVALID_REVISION':
            raise CaptureError('INVALID_OPEN_MATCHDAY_REVISION') from exc
        raise
