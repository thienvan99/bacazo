"""Disabled source ingress candidate. Pure functions only, no network, filesystem,
DB, model execution, admission or permission grant. Input bytes must come from a
separately authorized acquisition step; do not run on real bytes under HOLD.
"""
from dataclasses import dataclass
import re
from vendor.openfootball_adapter import parse_snapshot, LEAGUES, FILE_CODES
from prepare_m0b import prepare_snapshot

@dataclass(frozen=True)
class SourceRoute:
    season: str
    league: str
    relative_path: str
    archive_member: str


def route_for(season: str, league: str) -> SourceRoute:
    if not isinstance(season, str) or not re.fullmatch(r'20\d{2}-\d{2}', season):
        raise ValueError('invalid season')
    if (int(season[:4]) + 1) % 100 != int(season[-2:]):
        raise ValueError('invalid season sequence')
    if not isinstance(league, str) or league not in LEAGUES:
        raise ValueError('invalid league')
    path = f'{season}/{FILE_CODES[league]}.json'
    return SourceRoute(season, league, path, f'JSON_NGUON/{path}')


def routes_for_season(season: str):
    return tuple(route_for(season, league) for league in ('en', 'es', 'de', 'it', 'fr', 'en.2'))


def stage_received_bytes(raw: bytes, *, source_path: str, season: str, league: str,
                         nominal_day: str, source_kind: str):
    """Staging-only wiring for future authorized input. Nominal day is NOT trusted
    observation time. Caller-supplied source_kind is NOT provenance evidence.
    No forecast, admission, persistence or Official90 may result from this call.
    Score observations are separated from prepared model requests.
    """
    route = route_for(season, league)
    if source_kind not in ('SYNTHETIC_FIXTURE', 'RESEARCH_ARCHIVE', 'LIVE_CANDIDATE'):
        raise ValueError('unknown source kind')
    expected = route.archive_member if source_kind == 'RESEARCH_ARCHIVE' else route.relative_path
    if source_path != expected:
        raise ValueError('source path mismatch')
    snapshot = parse_snapshot(raw, season=season, league=league)
    prepared = prepare_snapshot(snapshot, reference_day=nominal_day)
    return {
        'scope': 'SOURCE_STAGING_ONLY_NOT_ADMITTED',
        'source': {'kind_claim': source_kind, 'path': source_path,
                   'sha256': snapshot['source_sha256'], 'nominal_day': nominal_day,
                   'trusted_observed_at': None, 'receipt': None},
        'fixtures': snapshot['fixture_candidates'],
        'unverified_observations': snapshot['outcome_observations'],
        'prepared_model_requests': prepared['requests'],
        'exclusions': prepared['exclusions'],
        'gates': {'capture': 'HOLD', 'source_rights': 'HOLD', 'admission': 'HOLD',
                  'forecast': 'HOLD', 'official90': 'HOLD', 'main_db': 'HOLD'},
        'official_forecasts': 0, 'official90_count': 0,
    }


def acquire_live(*args, **kwargs):
    """Intentionally disabled: no way to enable by passing a flag or fake receipt."""
    raise PermissionError('C_CAPTURE_EXEC HOLD: authorized transport and evidence not configured')
