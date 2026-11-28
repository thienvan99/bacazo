"""Owner-supplied current fixture feed for clubs with no usable automatic route."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re

from bacazo_scoreline.history import normalize_team_name
from kickoff_time import ICT
from vendor.openfootball_adapter import bad_constant, unique_object

DEFAULT_PATH = Path(__file__).resolve().parent / 'data' / 'owner_schedule68.json'
MAX_BYTES = 2 * 1024 * 1024
SCHEMA = 'BACAZO_OWNER_FIXTURES_V1'
STAMP = re.compile(r'20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z')
PROVIDER = 'owner-schedule'


def _utc(value):
    if type(value) is not str or not STAMP.fullmatch(value):
        raise ValueError('Expected UTC date and time YYYY-MM-DDTHH:MM:SSZ')
    return datetime.fromisoformat(value[:-1] + '+00:00')


def _team(value):
    if type(value) is not str or not 0 < len(value) <= 180 or any(ord(c) < 32 for c in value):
        raise ValueError('Invalid team name')
    return ' '.join(value.split())


class OwnerSchedule:
    def __init__(self, path):
        self.path = Path(path)
        self._file_stamp = None
        self._parsed = None

    def _load(self, history):
        if self.path.is_symlink():
            raise ValueError('Linked schedules are unsupported')
        with self.path.open('rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
        if not 0 < len(raw) <= MAX_BYTES:
            raise ValueError('Invalid schedule size')
        doc = json.loads(raw, object_pairs_hook=unique_object, parse_constant=bad_constant)
        if not isinstance(doc, dict) or doc.get('schema') != SCHEMA or not isinstance(doc.get('fixtures'), list):
            raise ValueError('Invalid fixture document')
        updated = _utc(doc['updated_utc'])
        digest = sha256(raw).hexdigest()
        leagues, seen = defaultdict(list), set()
        for row in doc['fixtures']:
            code = row['league_code']
            if history.competition_kinds.get(code) != 'club_league' or not history.matches_by_league.get(code):
                raise ValueError('League has no eligible club history')
            kickoff = _utc(row['kickoff_utc'])
            home, away = map(_team, (row['home'], row['away']))
            h, a = map(normalize_team_name, (home, away))
            # The supplied local date is used only for season lookup/display, never to infer kickoff UTC.
            local_day = kickoff.astimezone(ICT).date().isoformat()
            identity = code, local_day, h, a
            if h == a or identity in seen:
                raise ValueError('Duplicate or self fixture')
            seen.add(identity)
            key = sha256(json.dumps(identity, separators=(',', ':')).encode('utf8')).hexdigest()
            local_season = row.get('season')
            if type(local_season) is not str or re.fullmatch(r'20\d\d(?:-\d\d)?', local_season) is None:
                raise ValueError('A source season is required')
            leagues[code].append((kickoff, {
                'candidate_key': key, 'league': code, 'season': local_season, 'date': local_day,
                'home': home, 'away': away, 'kickoff_utc': row['kickoff_utc'],
                'source_time_raw': row['kickoff_utc'][11:], 'source_provider': PROVIDER,
                'source_ref': {'provider': PROVIDER, 'source_sha256': digest, 'revision': digest,
                               'time_semantics': 'OWNER_PROVIDED_EXPLICIT_UTC'},
            }))
        return updated, digest, len(raw), leagues

    def parts(self, now, history, covered):
        try:
            info = self.path.stat()
            stamp = info.st_mtime_ns, info.st_size, info.st_ino
            if stamp != self._file_stamp:
                self._parsed = self._load(history)
                self._file_stamp = stamp
            updated, digest, byte_count, leagues = self._parsed
        except FileNotFoundError:
            self._file_stamp, self._parsed = None, None
            return [], 'NOT_CONFIGURED'
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
            self._file_stamp, self._parsed = None, None
            return [], 'INVALID'
        if not now - timedelta(hours=48) <= updated <= now + timedelta(minutes=5):
            return [], 'STALE_OR_FUTURE'
        parts = []
        for code, rows in sorted(leagues.items()):
            if code in covered:
                continue
            upcoming = [fixture.copy() for instant, fixture in rows if instant > now.astimezone(timezone.utc)]
            if upcoming:
                parts.append({'league': code, 'fixture_candidates': upcoming,
                              'source': {'provider': PROVIDER, 'revision': digest, 'sha256': digest,
                                         'size': byte_count, 'url': None}})
        return parts, 'READY' if parts else 'NO_UPCOMING_ADDITIONS'
