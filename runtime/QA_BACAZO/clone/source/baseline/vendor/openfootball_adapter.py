"""BACAZO V1: pure schema adapter candidate. No file/network/DB/forecast IO.
Output is staging only; not admitted fixtures or verified results.
"""
from datetime import date, time
import hashlib
import json
import re
import unicodedata

# Exact BALL20V2 19-league scope. This parser supports a league only when the
# corresponding season/file exists at the pinned OpenFootball revision.
LEAGUES = frozenset((
    'en', 'es', 'de', 'it', 'fr',
    'nl.1', 'pt.1', 'en.2', 'de.2', 'it.2', 'en.3', 'en.4',
    'es.2', 'fr.2', 'at.1', 'be.1', 'ch.1', 'sco.1', 'tr.1',
))
FILE_CODES = {
    'en':'en.1', 'es':'es.1', 'de':'de.1', 'it':'it.1', 'fr':'fr.1',
    'nl.1':'nl.1', 'pt.1':'pt.1', 'en.2':'en.2', 'de.2':'de.2',
    'it.2':'it.2', 'en.3':'en.3', 'en.4':'en.4', 'es.2':'es.2',
    'fr.2':'fr.2', 'at.1':'at.1', 'be.1':'be.1', 'ch.1':'ch.1',
    'sco.1':'sco.1', 'tr.1':'tr.1',
}
assert len(LEAGUES) == len(FILE_CODES) == 19
assert set(FILE_CODES) == set(LEAGUES)
assert len(set(FILE_CODES.values())) == 19
MAX_BYTES = 4 * 1024 * 1024

class InvalidSnapshot(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise InvalidSnapshot(message)


def unique_object(pairs):
    out = {}
    for k, v in pairs:
        require(k not in out, 'duplicate JSON member')
        out[k] = v
    return out


def bad_constant(value):
    raise InvalidSnapshot('invalid JSON constant')


def team(value):
    require(isinstance(value, str) and 0 < len(value) <= 180, 'invalid team')
    require(value == value.strip() and not any(unicodedata.category(c).startswith('C') for c in value), 'invalid team whitespace/control')
    return unicodedata.normalize('NFC', value)


def parse_snapshot(raw: bytes, *, season: str, league: str):
    """One complete source JSON file; fail atomically on ambiguous input.
    season/league must be supplied by vetted source path, not guessed from name.
    Does not claim source identity, time availability, UTC or official90.
    """
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES, 'invalid byte length')
    require(isinstance(league, str) and league in LEAGUES, 'unsupported league')
    require(isinstance(season, str) and re.fullmatch(r'20\d{2}-\d{2}', season) is not None, 'invalid season')
    require((int(season[:4])+1)%100 == int(season[-2:]), 'invalid season sequence')
    try:
        doc = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_object, parse_constant=bad_constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise InvalidSnapshot('invalid JSON: '+str(exc)) from exc
    require(isinstance(doc, dict) and isinstance(doc.get('matches'), list), 'missing matches array')
    require(0 < len(doc['matches']) <= 760, 'invalid match count')
    sha = hashlib.sha256(raw).hexdigest()
    fixtures, observations, seen = [], [], set()
    for i, m in enumerate(doc['matches']):
        require(isinstance(m, dict), 'invalid match object')
        h, a = team(m.get('team1')), team(m.get('team2'))
        require(h.casefold() != a.casefold(), 'same team')
        d = m.get('date')
        require(isinstance(d, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', d) is not None, 'invalid date')
        try:
            parsed = date.fromisoformat(d)
        except ValueError as exc:
            raise InvalidSnapshot('invalid calendar date') from exc
        require(parsed.year in (int(season[:4]), int(season[:4])+1), 'date outside source season years')
        clock = m.get('time')
        # Source time is opaque optional metadata; never convert local time to UTC.
        require(clock is None or isinstance(clock, str) and len(clock) <= 40, 'invalid time metadata')
        status = m.get('status')
        require(status is None or isinstance(status, str) and len(status) <= 80, 'invalid status')
        status_norm = (status or '').strip().casefold()
        if status_norm in ('canceled','cancelled','abandoned'):
            state = 'CANCELLED_OR_ABANDONED_SOURCE'
        elif status_norm in ('postponed','suspended'):
            state = 'POSTPONED_OR_SUSPENDED_SOURCE'
        elif status_norm not in ('','scheduled','finished','ft','final','completed'):
            state = 'UNKNOWN_SOURCE_STATUS'
        else:
            state = 'NO_SCORE_SOURCE'
        s = m.get('score')
        if isinstance(s, dict):
            if 'ft' not in s:
                require(not s, 'score object without ft')
                s = None
            else:
                s = s['ft']
        if s is not None:
            require(isinstance(s, list) and len(s)==2 and all(type(x) is int and 0 <= x <= 100 for x in s), 'invalid score pair')
            require(state not in ('CANCELLED_OR_ABANDONED_SOURCE','POSTPONED_OR_SUSPENDED_SOURCE'), 'score conflicts with source status')
            require(status_norm != 'scheduled', 'score conflicts with scheduled status')
            if state != 'UNKNOWN_SOURCE_STATUS':
                state = 'SCORE_SOURCE_UNVERIFIED'
        # Provisional candidate key only. Same home/away pairing once per league/season.
        # Date and round intentionally excluded to keep key stable on reschedule.
        key = json.dumps([season, league, h, a], ensure_ascii=False, separators=(',', ':'))
        folded = (season, league, h.casefold(), a.casefold())
        require(folded not in seen, 'duplicate or ambiguous pairing')
        seen.add(folded)
        ref = {'source_sha256': sha, 'row_index': i, 'source_path': f'{season}/{FILE_CODES[league]}.json', 'provider': 'openfootball'}
        # Fixture projection is outcome-free (no score/status fields that signal an outcome).
        fixtures.append({'candidate_key':key,'season':season,'league':league,'date':d,'home':h,'away':a,'source_time_raw':clock,'source_ref':ref.copy(),'source_provider':'openfootball'})
        observations.append({'candidate_key':key,'source_status_raw':status,'state':state,'source_score':s,'official90_verified':False,'source_ref':ref.copy()})
    return {'scope':'STAGING_ONLY_NOT_ADMITTED','source_sha256':sha,'fixture_candidates':fixtures,'outcome_observations':observations}
