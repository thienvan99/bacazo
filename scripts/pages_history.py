from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from bacazo_scoreline.history import HistoryStore, normalize_team_name

OPENLIGA = 'https://api.openligadb.de'
ASA = 'https://app.americansocceranalysis.com/api/v1/mls'
SOURCES = {
    'OpenLigaDB': {'url': 'https://www.openligadb.de/en/license', 'license': 'ODbL-1.0'},
    'American Soccer Analysis': {'url': 'https://app.americansocceranalysis.com/api/v1/openapi.json',
                                'license': 'CC-BY-SA-4.0'},
}
OPENLIGA_CODES = {'de.1': ('bl1', 34), 'de.2': ('bl2', 34), 'de.3': ('bl3', 38), 'en.1': ('pl', 38)}
ALIASES = {
    'de.1': {'TSG Hoffenheim': 'TSG 1899 Hoffenheim'},
    'en.1': {
        'AFC Bournemouth': 'Bournemouth', 'Brentford F.C.': 'Brentford FC',
        'Brighton & Hove Albion': 'Brighton & Hove Albion FC',
        'Coventry City': 'Coventry City FC', 'FC Arsenal': 'Arsenal FC',
        'FC Liverpool': 'Liverpool FC', 'Hull City': 'Hull City AFC',
        'Ipswich Town': 'Ipswich Town FC', 'Leeds United': 'Leeds United FC',
        'Manchester City': 'Manchester City FC', 'Nottingham Forest': 'Nottingham Forest FC',
        'Sunderland': 'Sunderland AFC',
    },
    'mls': {
        'Chicago Fire FC': 'Chicago Fire', 'Houston Dynamo FC': 'Houston Dynamo',
        'LA Galaxy': 'Los Angeles Galaxy', 'New York Red Bulls': 'New York RB',
        'Orlando City SC': 'Orlando City', 'Portland Timbers FC': 'Portland Timbers',
        'Seattle Sounders FC': 'Seattle Sounders', 'Vancouver Whitecaps FC': 'Vancouver Whitecaps',
    },
}
MAX_BYTES = 4 * 1024 * 1024
REFRESH_INTERVAL = timedelta(hours=6)


def fetch_json(url):
    request = Request(url, headers={
        'User-Agent': 'BACAZO/41 (+https://github.com/thienvan99/bacazo/issues)',
        'Accept': 'application/json',
    })
    with urlopen(request, timeout=12) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('Result response too large')
    return json.loads(raw)


def valid_score(home, away):
    return all(type(goals) is int and 0 <= goals <= 100 for goals in (home, away))


def openliga_rows(payload, slug, season, rounds):
    if not isinstance(payload, list):
        raise ValueError('Unexpected OpenLigaDB response')
    for match in payload:
        if (match['leagueShortcut'] != slug or str(match['leagueSeason']) != str(season)
                or not 1 <= match['group']['groupOrderID'] <= rounds or match['matchIsFinished'] is not True):
            continue
        finals = [r for r in match['matchResults'] if r.get('resultTypeKind') == 'After90Minutes']
        if len(finals) != 1:
            continue
        result = finals[0]
        day = date.fromisoformat(match['matchDateTime'][:10])
        yield (str(match['matchID']), day.isoformat(), match['team1']['teamName'], match['team2']['teamName'],
               result['pointsTeam1'], result['pointsTeam2'])


def openliga_feed(slug, season, rounds, prior, now, current_season):
    if season != current_season:
        if prior and now - datetime.fromisoformat(prior['downloaded_utc']) < timedelta(days=30):
            return prior['revision'], prior['rows'], prior['downloaded_utc']
        revision = str(season)
    else:
        group = fetch_json(f'{OPENLIGA}/getcurrentgroup/{slug}')['groupOrderID']
        round_ids = range(max(1, group - 1), min(rounds, group + 1) + 1)
        markers = [fetch_json(f'{OPENLIGA}/getlastchangedate/{slug}/{season}/{r}') for r in round_ids]
        revision = sha256(json.dumps([group, markers], separators=(',', ':')).encode()).hexdigest()
        # Refresh periodically even if recent rounds are unchanged, for older rescheduled matches.
        if (prior and prior['revision'] == revision
                and now - datetime.fromisoformat(prior['downloaded_utc']) < timedelta(days=7)):
            return revision, prior['rows'], prior['downloaded_utc']
    payload = fetch_json(f'{OPENLIGA}/getmatchdata/{slug}/{season}')
    return revision, list(openliga_rows(payload, slug, season, rounds)), now.isoformat()


def asa_feed(first_year, last_year, now):
    teams = {row['team_id']: row['team_name'] for row in fetch_json(f'{ASA}/teams')}
    query = urlencode({'season_name': ','.join(str(y) for y in range(first_year, last_year + 1)),
                       'stage_name': 'Regular Season', 'status': 'FullTime'})
    matches = fetch_json(f'{ASA}/games?{query}')
    rows = []
    for match in matches:
        if (match['status'] != 'FullTime' or match['knockout_game'] is not False
                or not first_year <= int(match['season_name']) <= last_year):
            continue
        rows.append((match['game_id'], date.fromisoformat(match['date_time_utc'][:10]).isoformat(),
                     teams[match['home_team_id']], teams[match['away_team_id']],
                     match['home_score'], match['away_score']))
    revision = sha256(json.dumps(sorted(rows), separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    return revision, rows, now.isoformat()


def checked_rows(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError('No completed results')
    by_id = {}
    for row in rows:
        ident, day, home, away, hg, ag = row
        if (not isinstance(ident, str) or not ident or date.fromisoformat(day).isoformat() != day
                or normalize_team_name(home) == normalize_team_name(away) or not valid_score(hg, ag)):
            raise ValueError('Invalid completed result')
        normalized = (ident, day, home, away, hg, ag)
        if ident in by_id and by_id[ident] != normalized:
            raise ValueError('Conflicting match identity')
        by_id[ident] = normalized
    return sorted(by_id.values())


def update_feed(cache_dir, name, provider, fetch, now):
    path = cache_dir / f'{name}.json' if cache_dir is not None else None
    previous = None
    try:
        previous = json.loads(path.read_text(encoding='utf8')) if path and path.is_file() else None
        if previous is not None:
            if previous['provider'] != provider or previous['license'] != SOURCES[provider]['license']:
                raise ValueError('Unexpected cache source')
            previous['rows'] = checked_rows(previous['rows'])
            previous.setdefault('downloaded_utc', previous['checked_utc'])
            datetime.fromisoformat(previous['downloaded_utc'])
            if now - datetime.fromisoformat(previous['checked_utc']) < REFRESH_INTERVAL:
                return previous
    except (OSError, ValueError, KeyError, TypeError):
        previous = None
    try:
        revision, rows, downloaded_utc = fetch(previous)
        rows = checked_rows(rows)
        if previous and len(rows) < len(previous['rows']):
            raise ValueError('Incomplete source response')
        current = {'provider': provider, 'license': SOURCES[provider]['license'], 'url': SOURCES[provider]['url'],
                   'checked_utc': now.isoformat(), 'downloaded_utc': downloaded_utc,
                   'revision': revision, 'rows': rows}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f'History {name}: {type(exc).__name__}; ' + ('using previous results' if previous else 'using original history'),
              flush=True)
        return previous
    if path is not None:
        pending = path.with_suffix('.tmp')
        pending.write_text(json.dumps(current, ensure_ascii=False, separators=(',', ':')), encoding='utf8')
        pending.replace(path)
    return current


def refresh_history(history: HistoryStore, cache_dir: Path | None, now: datetime):
    """Attach recent licensed results to the original model history for the Pages build."""
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
    anchors = {code: rows[-1].match_date for code, rows in history.matches_by_league.items() if rows}
    start_season = now.year - (now.month < 8)
    sources = []
    for code, (slug, rounds) in OPENLIGA_CODES.items():
        first_year = anchors[code].year - (anchors[code].month < 8)
        for season in range(first_year, start_season + 1):
            sources.append((code, f'openligadb-{slug}-{season}', 'OpenLigaDB',
                            lambda previous, s=slug, y=season, r=rounds: openliga_feed(s, y, r, previous, now, start_season)))
    first_year = anchors['mls'].year
    sources.append(('mls', f'asa-mls-{first_year}-{now.year}', 'American Soccer Analysis',
                    lambda _: asa_feed(first_year, now.year, now)))

    def load(spec):
        code, key, provider, fetch = spec
        return code, key, provider, update_feed(cache_dir, key, provider, fetch, now)

    with ThreadPoolExecutor(max_workers=4) as pool:
        feeds = list(pool.map(load, sources))
    rows_by_league = {}
    names = {code: {normalize_team_name(name): name for match in history.matches_by_league[code]
                    for name in (match.home_team, match.away_team)} for code, *_ in sources}
    summaries = {}
    today = now.astimezone(timezone.utc).date()
    for code, key, provider, snapshot in feeds:
        if not snapshot:
            continue
        rows = rows_by_league.setdefault(code, {})
        for _, day, home, away, hg, ag in snapshot['rows']:
            if not anchors[code] < date.fromisoformat(day) < today:
                continue
            home, away = (ALIASES.get(code, {}).get(name, name) for name in (home, away))
            home_key, away_key = normalize_team_name(home), normalize_team_name(away)
            if home_key not in names[code] or away_key not in names[code] or home_key == away_key:
                continue
            pair = (day, home_key, away_key)
            row = dict(league_code=code, date=day, home_team=names[code][home_key], away_team=names[code][away_key],
                       home_goals=hg, away_goals=ag, source=provider)
            rows[pair] = row if pair not in rows or rows[pair] == row else None
        history.source_revisions[key] = snapshot['revision']

    additions = []
    for code, rows in rows_by_league.items():
        usable = [row for row in rows.values() if row is not None]
        if usable:
            additions.extend(usable)
            summaries[code] = {'added': len(usable), 'previous_result_date': anchors[code].isoformat(),
                               'last_result_date': max(row['date'] for row in usable),
                               'source': usable[0]['source'], **SOURCES[usable[0]['source']]}
    if additions:
        counts = history.add_completed_matches(additions)
        if counts['added'] != len(additions):
            raise ValueError('Result refresh disagrees with checked rows')
    print('History refresh:', sum(item['added'] for item in summaries.values()), 'results;',
          {code: item['added'] for code, item in summaries.items()}, flush=True)
    return summaries
