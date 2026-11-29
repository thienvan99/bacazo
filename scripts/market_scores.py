"""Generate score-only football forecasts from market data in the Pages build."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from itertools import accumulate
import json
from math import exp, isfinite, sqrt
import unicodedata
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = 'https://api.the-odds-api.com/v4/sports/'
WEEK = timedelta(days=7)
CACHE_AGE = timedelta(days=3)
ROUTES = {
    'ar.1': 'argentina_primera_division', 'at.1': 'austria_bundesliga', 'au.1': 'australia_aleague',
    'be.1': 'belgium_first_div', 'br.1': 'brazil_campeonato', 'br.2': 'brazil_serie_b',
    'ch.1': 'switzerland_superleague', 'de.1': 'germany_bundesliga', 'de.2': 'germany_bundesliga2',
    'de.3': 'germany_liga3', 'dk.1': 'denmark_superliga', 'en.1': 'epl', 'en.2': 'efl_champ',
    'en.3': 'england_league1', 'en.4': 'england_league2', 'es.1': 'spain_la_liga',
    'es.2': 'spain_segunda_division', 'fr.1': 'france_ligue_one', 'fr.2': 'france_ligue_two',
    'gr.1': 'greece_super_league', 'it.1': 'italy_serie_a', 'it.2': 'italy_serie_b',
    'jp.1': 'japan_j_league', 'mls': 'usa_mls', 'mx.1': 'mexico_ligamx',
    'nl.1': 'netherlands_eredivisie', 'no.1': 'norway_eliteserien', 'pl.1': 'poland_ekstraklasa',
    'pt.1': 'portugal_primeira_liga', 'ru.1': 'russia_premier_league', 'sco.1': 'spl',
    'se.1': 'sweden_allsvenskan', 'tr.1': 'turkey_super_league', 'uefa.cl': 'uefa_champs_league',
    'uefa.conf': 'uefa_europa_conference_league', 'uefa.el': 'uefa_europa_league',
}
LEAGUE_ALIASES = {'en': 'en.1', 'es': 'es.1', 'de': 'de.1', 'it': 'it.1', 'fr': 'fr.1'}
TEAM_ALIASES = {
    'en.1': {'brighton': 'brighton and hove albion', 'wolves': 'wolverhampton wanderers',
             'man utd': 'manchester united', 'man city': 'manchester city', 'newcastle': 'newcastle united'},
    'de.1': {'bayern munich': 'bayern munchen', 'bayern munich sv': 'bayern munchen',
             'borussia mgladbach': 'borussia monchengladbach', 'mainz': '1 fsv mainz 05',
             'koln': '1 koln', 'union berlin': '1 union berlin', 'sv elversberg': 'sv 07 elversberg',
             'hoffenheim': 'tsg 1899 hoffenheim', 'freiburg': 'sc freiburg'},
    'br.1': {'flamengo rj': 'flamengo', 'cr flamengo': 'flamengo', 'se palmeiras': 'palmeiras',
             'chapecoense sc': 'chapecoense', 'chapecoense af': 'chapecoense', 'af chapecoense': 'chapecoense'},
    'es.1': {'atletico madrid': 'atletico de madrid', 'athletic bilbao': 'athletic club',
             'real betis': 'real betis balompie', 'espanyol': 'rcd espanyol'},
    'fr.1': {'psg': 'paris saint germain', 'paris sg': 'paris saint germain',
             'marseille': 'olympique de marseille', 'lyon': 'olympique lyonnais'},
    'it.1': {'inter milan': 'inter', 'internazionale milano': 'inter', 'inter milano': 'inter',
             'milan': 'ac milan'},
}


def team_key(name, code):
    normalized = unicodedata.normalize('NFKD', name.casefold().replace('&', ' and '))
    letters = ''.join(c if c.isalnum() else ' ' for c in normalized if not unicodedata.combining(c))
    parts = letters.split()
    # Strip only club designators at the ends, preserving city and reserve-team suffixes.
    while len(parts) > 1 and parts[0] in ('fc', 'afc', 'cf'):
        parts.pop(0)
    while len(parts) > 1 and parts[-1] in ('fc', 'afc', 'cf'):
        parts.pop()
    name = ' '.join(parts)
    return TEAM_ALIASES.get(code, {}).get(name, name)


def parse_time(value):
    if not isinstance(value, str):
        raise ValueError('Missing timestamp')
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.utcoffset() is None:
        raise ValueError('Missing UTC offset')
    return stamp.astimezone(timezone.utc)


def utc_text(stamp):
    return stamp.isoformat(timespec='seconds').replace('+00:00', 'Z')


def shin(prices):
    if not all(type(p) in (int, float) and isfinite(p) and p > 1 for p in prices):
        return None
    raw = [1 / p for p in prices]
    total = sum(raw)
    if total < 1 - 1e-10:
        return None
    if total <= 1:
        return [p / total for p in raw]

    def adjusted(z):
        # Rationalized form avoids cancellation when z approaches 1.
        return [2 * q / (sqrt(z * z + 4 * (1 - z) * q) + z)
                for p in raw if (q := p * p / total) > 0]

    lo, hi = 0.0, 1.0
    for _ in range(48):
        mid = (lo + hi) / 2
        if sum(adjusted(mid)) > 1:
            lo = mid
        else:
            hi = mid
    return adjusted((lo + hi) / 2)


def fit_scores(outcomes, totals):
    from scipy.optimize import minimize
    from bacazo_scoreline.engine import _poisson_distribution, score_matrix

    def loss(rates):
        home, away = map(float, rates)
        hp = _poisson_distribution(home, 5e-12)
        ap = _poisson_distribution(away, 5e-12)
        cdf = tuple(accumulate(ap))
        mass = sum(hp) * cdf[-1]
        p_home = sum(p * cdf[min(g - 1, len(cdf) - 1)] for g, p in enumerate(hp) if g) / mass
        p_draw = sum(h * a for h, a in zip(hp, ap)) / mass
        total = home + away
        p_under = exp(-total) * (1 + total + total * total / 2)
        fitted = (p_home, p_draw, 1 - p_home - p_draw, 1 - p_under, p_under)
        return sum((pred - target) ** 2 for pred, target in zip(fitted, (*outcomes, *totals), strict=True))

    fit = minimize(loss, (1.5, 1.2), method='L-BFGS-B', bounds=[(0.08, 8.0)] * 2)
    if not fit.success or not isfinite(fit.fun):
        return None
    matrix, _ = score_matrix(*map(float, fit.x), 0.0)
    return [[home, away] for _, home, away in sorted(matrix, key=lambda row: (-row[0], row[1], row[2]))[:3]]


def event_scores(event, observed):
    home, away = event['home_team'], event['away_team']
    for book in sorted(event.get('bookmakers', []), key=lambda b: b['key'] != 'pinnacle'):
        markets = {}
        for market in book['markets']:
            stamp = parse_time(market.get('last_update') or book['last_update'])
            if not observed - timedelta(days=1) <= stamp <= observed:
                continue
            if market['key'] == 'h2h':
                entries = market['outcomes']
                labels = home, 'Draw', away
            elif market['key'] == 'totals':
                entries = [row for row in market['outcomes'] if row.get('point') == 2.5]
                labels = 'Over', 'Under'
            else:
                continue
            prices = {row['name']: row['price'] for row in entries}
            if len(entries) == len(labels) and set(prices) == set(labels):
                markets[market['key']] = shin([prices[label] for label in labels])
        if markets.get('h2h') and markets.get('totals'):
            scores = fit_scores(markets['h2h'], markets['totals'])
            if scores:
                return scores
    return None


def request_data(path, key, **query):
    url = API + path + ('?' + urlencode(query) if query else '')
    with urlopen(Request(url, headers={'x-api-key': key}), timeout=10) as response:
        raw = response.read(4_000_001)
        remaining = int(response.headers.get('x-requests-remaining', '0'))
    if len(raw) > 4_000_000:
        raise ValueError('Provider response is too large')
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError('Provider response is not a list')
    return data, remaining


def fixture_index(fixtures, now):
    index = defaultdict(lambda: defaultdict(list))
    for fixture in fixtures:
        code = LEAGUE_ALIASES.get(fixture['league'], fixture['league'])
        if (code not in ROUTES or fixture.get('calendar_kind') in ('CONFLICT', 'INACTIVE')
                or fixture.get('source_provider') == 'qa-forecast-capture'):
            continue
        day = datetime.fromisoformat(fixture['date']).date()
        if not now.date() - timedelta(days=1) <= day <= (now + WEEK).date() + timedelta(days=1):
            continue
        pair = tuple(team_key(fixture[k], code) for k in ('home', 'away'))
        index[code][pair].append(fixture)
    return index


def match_fixture(event, league, candidates):
    pair = tuple(team_key(event[k], league) for k in ('home_team', 'away_team'))
    kickoff = parse_time(event['commence_time'])
    matched = []
    for fixture in candidates.get(pair, ()):
        if fixture.get('calendar_kickoff_utc'):
            limit = timedelta(minutes=45) if fixture['calendar_kind'] in ('SOURCE_OFFSET', 'SUPPLEMENTED') else timedelta(hours=6)
            if abs(kickoff - parse_time(fixture['calendar_kickoff_utc'])) <= limit:
                matched.append(fixture)
        else:
            # The fixture has a date but may use the venue's local calendar.
            # Accept an adjacent date only if the ordered pairing is still unique.
            day = datetime.fromisoformat(fixture['date']).date()
            if abs((kickoff.date() - day).days) <= 1:
                matched.append(fixture)
    return matched[0] if len(matched) == 1 else None


def load_cache(path):
    if path and path.is_file():
        try:
            value = json.loads(path.read_text(encoding='utf-8'))
            if value.get('version') == 1:
                return value
        except (OSError, ValueError, AttributeError):
            pass
    return {'version': 1, 'attempts': {}, 'scores': {}}


def refresh(fixtures, key, path, now):
    index = fixture_index(fixtures, now)
    data = load_cache(path)
    attempts, scores = data['attempts'], data['scores']
    ids = {f['candidate_key']: f for f in fixtures if f.get('calendar_kind') not in ('INACTIVE', 'CONFLICT')}
    scores = {ident: row for ident, row in scores.items() if ident in ids
              and parse_time(row['kickoff_utc']) > now
              and now - parse_time(row['observed_utc']) <= CACHE_AGE
              and row['fixture_date'] == ids[ident]['date']
              and row['fixture_clock'] == ids[ident].get('calendar_kickoff_utc')}
    data['scores'] = scores

    if key:
        try:
            import scipy.optimize  # Keep the regular Pages build usable if trial dependencies fail.
            sports, remaining = request_data('', key)
            active = {s['key'] for s in sports if s.get('active') is True}
        except (ImportError, OSError, ValueError, KeyError, TypeError) as exc:
            print('Score data unavailable:', type(exc).__name__, getattr(exc, 'code', ''), flush=True)
            active, remaining = set(), 0
        today = now.date().isoformat()
        already = sum(day == today for day in attempts.values())
        bootstrap = not attempts and remaining >= 450
        limit = len(ROUTES) if bootstrap else max(0, 6 - already)
        available = sorted((league for league in index if 'soccer_' + ROUTES[league] in active
                            and attempts.get(league) != today),
                           key=lambda c: (attempts.get(c, ''), min(f['date'] for rows in index[c].values() for f in rows)))
        for league in available[:limit]:
            if remaining < 2:
                break
            sport = 'soccer_' + ROUTES[league]
            attempts[league] = today
            try:
                events, remaining = request_data(sport + '/odds/', key, regions='eu', markets='h2h,totals',
                                                 oddsFormat='decimal', commenceTimeFrom=utc_text(now),
                                                 commenceTimeTo=utc_text(now + WEEK))
            except HTTPError as exc:
                print('Score data route:', league, exc.code, flush=True)
                if exc.code in (401, 403, 429):
                    break
                continue
            except (OSError, ValueError):
                print('Score data route unavailable:', league, flush=True)
                continue

            observed = datetime.now(timezone.utc)
            linked = []
            for event in events:
                try:
                    kickoff = parse_time(event['commence_time'])
                    if event['sport_key'] != sport or not observed < kickoff <= now + WEEK:
                        continue
                    fixture = match_fixture(event, league, index[league])
                    if fixture is not None:
                        linked.append((fixture, event, kickoff))
                except (KeyError, TypeError, ValueError):
                    continue
            frequency = Counter(f['candidate_key'] for f, _, _ in linked)
            for fixture, event, kickoff in linked:
                ident = fixture['candidate_key']
                if frequency[ident] != 1:
                    scores.pop(ident, None)
                    continue
                try:
                    top = event_scores(event, observed)
                except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
                    continue
                if top:
                    scores[ident] = {'top3': top, 'observed_utc': utc_text(observed),
                                     'kickoff_utc': utc_text(kickoff), 'fixture_date': fixture['date'],
                                     'fixture_clock': fixture.get('calendar_kickoff_utc')}

    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix('.tmp')
        pending.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        pending.replace(path)
    return {ident: {field: row[field] for field in ('top3', 'observed_utc', 'kickoff_utc')}
            for ident, row in scores.items()}
