"""R3 calendar-only evidence. No network, writes, review or admission."""
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import re

SCHEMA = 'BALL20V2_KICKOFF_EVIDENCE_V2'
POLICY_REVISION = 'P5_SPORTSTATSAPI_DAILY_KICKOFF_SUPPLEMENT_R3_20261120'
POLICY_SHA256 = '8efa318a0c341b4f7965f349d59954e74d4ca56fa05c073e0a1adb9a58ddc80b'
R2_SHA256 = '2872b4ab51fe8c57e130769a20fdc089b35108ca6025813ead0def2a87566866'
LEAGUES = frozenset('en es de it fr en.2 en.3 en.4 de.2 it.2 es.2 fr.2 at.1 be.1 ch.1 sco.1 tr.1 nl.1 pt.1'.split())
MAX_ROWS = 6000
MAX_BYTES = 8 * 1024 * 1024
UTC = timezone.utc
ICT = timezone(timedelta(hours=7))
STAMP = re.compile(r'\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|[+-](?:(?:0\d|1[0-3]):[0-5]\d|14:00))\Z', re.ASCII)
HEX = re.compile(r'[0-9a-f]{64}\Z')
REV = re.compile(r'[0-9a-f]{40}\Z')
CREDIT = 'Data: Stadiro / SportStatsAPI'
CREDIT_URL = 'https://sportstatsapi.com'
RIGHTS_REFERENCE = 'P5_SPORTSTATSAPI_SUPPORT_RIGHTS_R2_20261120:' + R2_SHA256
ROW_FIELDS = frozenset('season league home away source_date observed_at_utc kickoff timezone source_reference provider provider_match_id provider_league_code provider_league_name payload_sha256 row_index request_date_from request_date_to start_at_raw attribution policy_revision schedule_provider schedule_revision schedule_payload_sha256 schedule_source_path schedule_row_index mapping_sha256 mapping_reference upstream_metadata_json'.split())


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parse_stamp(value):
    require(isinstance(value, str) and STAMP.fullmatch(value) and not value.endswith('-00:00'), 'explicit RFC3339 timestamp required')
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(UTC)


def stamp(value):
    require(isinstance(value, datetime) and value.utcoffset() is not None, 'aware datetime required')
    return value.astimezone(UTC).isoformat().replace('+00:00', 'Z')


def day(value):
    require(isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value, re.ASCII), 'invalid date')
    return date.fromisoformat(value)


def text(value, limit=500):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit and not any(ord(c) < 32 or ord(c) == 127 for c in value)


def key(row):
    provider = row.get('schedule_provider',row.get('source_provider'))
    home, away = row['home'], row['away']
    if provider == 'open-matchday': home, away = home.casefold(), away.casefold()
    return json.dumps([row['season'], row['league'], home, away], ensure_ascii=False, separators=(',', ':'))


def schedule_binding_matches(fixture, evidence):
    ref = fixture.get('source_ref') or {}
    return (fixture.get('source_provider') == evidence['schedule_provider']
            and ref.get('provider') == evidence['schedule_provider']
            and ref.get('revision', fixture.get('_calendar_source_revision')) == evidence['schedule_revision']
            and ref.get('source_sha256') == evidence['schedule_payload_sha256']
            and ref.get('source_path') == evidence['schedule_source_path']
            and ref.get('row_index') == evidence['schedule_row_index'])


def load_document(doc, now):
    """Return the legacy resolver's dictionary, retaining full R3 provenance.

    Any malformed/duplicate/stale row invalidates the file. This validates
    structure and bindings, not independent authentication or retention rights.
    """
    require(isinstance(now, datetime) and now.utcoffset() is not None, 'aware now required')
    now = now.astimezone(UTC)
    require(type(doc) is dict and set(doc) == {'schema','policy_sha256','rights_reference','observations'}, 'V2 document shape')
    require(doc['schema'] == SCHEMA and doc['policy_sha256'] == POLICY_SHA256 and doc['rights_reference'] == RIGHTS_REFERENCE, 'V2 policy/rights mismatch')
    rows = doc['observations']
    require(type(rows) is list and len(rows) <= MAX_ROWS, 'V2 row count')
    out, provider_ids = {}, set()
    for r in rows:
        require(type(r) is dict and set(r) == ROW_FIELDS, 'V2 row shape')
        require(all(text(v,8192 if k=='upstream_metadata_json' else 500) for k,v in r.items() if k not in {'row_index','schedule_row_index'}), 'V2 field')
        require(type(json.loads(r['upstream_metadata_json'])) is dict,'V2 upstream metadata')
        require(r['season'] == '2026-27' and r['league'] in LEAGUES, 'V2 competition')
        require(r['policy_revision'] == POLICY_REVISION and r['provider'] == 'sportstatsapi' and r['timezone'] == 'EXPLICIT_OFFSET', 'V2 provider/policy/timezone')
        require(r['attribution'] == CREDIT and r['source_reference'] == 'https://api.sportstatsapi.com/api/v1/soccer/matches', 'V2 attribution')
        require(all(HEX.fullmatch(r[k]) for k in ('payload_sha256','schedule_payload_sha256','mapping_sha256')) and REV.fullmatch(r['schedule_revision']), 'V2 digest/revision')
        require(r['schedule_provider'] in ('openfootball','open-matchday'), 'V2 schedule provider')
        require(type(r['row_index']) is int and 0 <= r['row_index'] < 100 and type(r['schedule_row_index']) is int and 0 <= r['schedule_row_index'] < 10000, 'V2 source row index')
        obs, kickoff = parse_stamp(r['observed_at_utc']), parse_stamp(r['kickoff'])
        require(r['observed_at_utc'].endswith('Z') and r['kickoff'].endswith('Z') and parse_stamp(r['start_at_raw']) == kickoff, 'V2 canonical UTC mismatch')
        require(timedelta(0) <= now-obs <= timedelta(hours=48), 'V2 stale or future observation')
        require(abs((kickoff.date()-day(r['source_date'])).days) <= 1, 'V2 source date mismatch')
        start, end = day(r['request_date_from']), day(r['request_date_to'])
        require(end-start == timedelta(days=21) and start <= kickoff.date() <= end and start == obs.date()-timedelta(days=7), 'V2 request window mismatch')
        k = key(r); pid = r['provider_match_id']
        require(k not in out and pid not in provider_ids, 'V2 ambiguous duplicate evidence')
        provider_ids.add(pid)
        digest = hashlib.sha256(json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(',',':')).encode()).hexdigest()
        out[k] = {**r, 'kickoff_utc':stamp(kickoff), 'original':r['start_at_raw'], 'rights_reference':RIGHTS_REFERENCE, 'evidence_sha256':digest, 'evidence_schema':SCHEMA}
    return out
