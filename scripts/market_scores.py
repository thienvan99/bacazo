"""Generate score-only football forecasts from market data in the Pages build."""
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
import json
from math import isfinite
import unicodedata
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = 'https://api.the-odds-api.com/v4/sports/'
FOOTBALL_API = 'https://v3.football.api-sports.io/'
FOOTBALL_ROUTES = {'en.1': 39, 'es.1': 140, 'uefa.cl': 2}
ICT = timezone(timedelta(hours=7))
WEEK = timedelta(days=7)
CACHE_AGE = timedelta(days=3)
CACHE_VERSION = 2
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
    'at.1': {'rb salzburg': 'salzburg'},
    'en.1': {'brighton': 'brighton and hove albion', 'wolves': 'wolverhampton wanderers',
             'man utd': 'manchester united', 'man city': 'manchester city', 'newcastle': 'newcastle united'},
    'de.1': {'bayern munich': 'bayern munchen', 'bayern munich sv': 'bayern munchen',
             'borussia mgladbach': 'borussia monchengladbach', 'mainz': '1 fsv mainz 05',
             'koln': '1 koln', 'union berlin': '1 union berlin', 'sv elversberg': 'sv 07 elversberg',
             'hoffenheim': 'tsg 1899 hoffenheim', 'tsg hoffenheim': 'tsg 1899 hoffenheim',
             'bayer leverkusen': 'bayer 04 leverkusen', 'freiburg': 'sc freiburg'},
    'br.1': {'flamengo rj': 'flamengo', 'cr flamengo': 'flamengo', 'se palmeiras': 'palmeiras',
             'chapecoense sc': 'chapecoense', 'chapecoense af': 'chapecoense', 'af chapecoense': 'chapecoense'},
    'es.1': {'atletico madrid': 'atletico de madrid', 'athletic bilbao': 'athletic club',
             'real betis': 'real betis balompie', 'espanyol': 'rcd espanyol'},
    'fr.1': {'psg': 'paris saint germain', 'paris sg': 'paris saint germain',
             'marseille': 'olympique de marseille', 'lyon': 'olympique lyonnais',
             'rennes': 'stade rennais', 'stade rennais fc 1901': 'stade rennais'},
    'it.1': {'inter milan': 'inter', 'internazionale milano': 'inter', 'inter milano': 'inter',
             'milan': 'ac milan'},
    'nl.1': {'zwolle': 'pec zwolle', 'az alkmaar': 'az', 'n e c nijmegen': 'nec nijmegen',
             'twente enschede': 'twente'},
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
    import numpy as np
    from scipy.optimize import root_scalar

    raw = [1 / p for p in prices]
    total = sum(raw)

    def adjusted(z):
        return [(np.sqrt(z ** 2 + 4 * (1 - z) * (p ** 2 / total)) - z) / (2 * (1 - z))
                for p in raw]

    def objective(z):
        return sum(adjusted(z)) - 1

    if objective(0) * objective(0.99) > 0:
        return None
    solved = root_scalar(objective, bracket=[0.0, 0.99], method='brentq')
    return adjusted(solved.root) if solved.converged else None


def fit_goals(outcomes, totals, max_goals=12):
    import numpy as np
    from scipy.optimize import minimize
    from scipy.stats import poisson

    goals = np.arange(max_goals)
    home_win, draw, away_win = outcomes
    over, under = totals

    def matrix(home, away):
        return np.outer(poisson.pmf(goals, home), poisson.pmf(goals, away))

    def loss(rates):
        home, away = rates
        if home <= 0.01 or away <= 0.01:
            return 1e6
        probabilities = matrix(home, away)
        p_home = np.sum(np.tril(probabilities, -1))
        p_draw = np.sum(np.diag(probabilities))
        p_away = np.sum(np.triu(probabilities, 1))
        p_under = (
            probabilities[0, 0] + probabilities[1, 0] + probabilities[0, 1] +
            probabilities[2, 0] + probabilities[1, 1] + probabilities[0, 2]
        )
        loss_outcomes = (p_home - home_win) ** 2 + (p_draw - draw) ** 2 + (p_away - away_win) ** 2
        loss_totals = ((1 - p_under) - over) ** 2 + (p_under - under) ** 2
        return loss_outcomes + loss_totals

    fit = minimize(loss, [1.5, 1.2], method='Nelder-Mead', options={'xatol': 1e-6, 'fatol': 1e-8})
    if not fit.success or not isfinite(fit.fun) or not all(rate > 0.01 for rate in fit.x):
        return None
    return float(fit.x[0]), float(fit.x[1]), float(fit.fun)


def fit_scores(outcomes, totals):
    from itertools import product
    from scipy.stats import poisson

    fitted = fit_goals(outcomes, totals)
    if fitted is None:
        return None
    goals = range(12)
    home = poisson.pmf(goals, fitted[0])
    away = poisson.pmf(goals, fitted[1])
    ranked = sorted(product(goals, repeat=2), key=lambda score: -home[score[0]] * away[score[1]])
    return [list(score) for score in ranked[:3]]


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
        remaining = quota_remaining(response.headers)
    if len(raw) > 4_000_000:
        raise ValueError('Provider response is too large')
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError('Provider response is not a list')
    return data, remaining


def quota_remaining(headers):
    value = headers.get('x-requests-remaining', '') if headers is not None else ''
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return None


def quota_status(remaining):
    if remaining is None:
        return {'state': 'unavailable'}
    state = {0: 'exhausted', 1: 'insufficient'}.get(remaining, 'ready')
    return {'state': state, 'remaining': remaining}


def odds_api_error(error):
    try:
        details = json.loads(error.read(4096))
        code = details.get('error_code') or details.get('code')
    except (OSError, ValueError, AttributeError):
        code = None
    if code == 'OUT_OF_USAGE_CREDITS' or quota_remaining(error.headers) == 0:
        return quota_status(0)
    if code in ('MISSING_KEY', 'INVALID_KEY', 'DEACTIVATED_KEY') or error.code in (401, 403):
        return {'state': 'key_required'}
    return {'state': 'unavailable'}


def odds_api_health(key):
    if not key:
        return set(), {'state': 'key_required'}
    try:
        sports, remaining = request_data('', key)
        return {s['key'] for s in sports if s.get('active') is True}, quota_status(remaining)
    except HTTPError as error:
        return set(), odds_api_error(error)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print('The Odds API status unavailable:', type(error).__name__, flush=True)
        return set(), {'state': 'unavailable'}


def football_request(path, key, **query):
    url = FOOTBALL_API + path + '?' + urlencode(query)
    with urlopen(Request(url, headers={'x-apisports-key': key}), timeout=10) as response:
        raw = response.read(4_000_001)
    if len(raw) > 4_000_000:
        raise ValueError('API-Football response is too large')
    data = json.loads(raw)
    if data.get('errors') or not isinstance(data.get('response'), list):
        raise ValueError('API-Football did not return a usable response')
    return data


def football_scores(item, observed):
    updated = parse_time(item['update'])
    if not observed - timedelta(days=1) <= updated <= observed:
        return None
    priority = {'pinnacle': 0, 'bet365': 1}
    for book in sorted(item.get('bookmakers', []), key=lambda b: priority.get(b['name'].casefold(), 2)):
        markets = {}
        for bet in book.get('bets', []):
            labels = {1: ('Home', 'Draw', 'Away'), 5: ('Over 2.5', 'Under 2.5')}.get(bet['id'])
            if labels is None:
                continue
            values = [v for v in bet['values'] if v['value'] in labels]
            if len(values) != len(labels) or {v['value'] for v in values} != set(labels):
                continue
            try:
                prices = {v['value']: float(v['odd']) for v in values}
            except (TypeError, ValueError):
                continue
            markets[bet['id']] = shin([prices[label] for label in labels])
        if markets.get(1) and markets.get(5):
            scores = fit_scores(markets[1], markets[5])
            if scores:
                return scores
    return None


def with_fixture_reference(fixture, kickoff, observed, top3):
    return {'top3': top3, 'observed_utc': utc_text(observed), 'kickoff_utc': utc_text(kickoff),
            'fixture_date': fixture['date'], 'fixture_clock': fixture.get('calendar_kickoff_utc')}


def fixture_kickoff(fixture):
    if fixture.get('calendar_kickoff_utc'):
        return parse_time(fixture['calendar_kickoff_utc'])
    day, time = fixture.get('calendar_date_ict'), fixture.get('calendar_time_ict')
    if day and time:
        return datetime.fromisoformat(day + 'T' + time).replace(tzinfo=ICT).astimezone(timezone.utc)
    return datetime.fromisoformat(fixture['date']).replace(tzinfo=timezone.utc)


def football_fallback(index, key, scores, attempts, now):
    today = now.date().isoformat()
    jobs = defaultdict(set)
    for code in index.keys() & FOOTBALL_ROUTES.keys():
        for group in index[code].values():
            for fixture in group:
                ident = fixture['candidate_key']
                day = fixture_kickoff(fixture).date().isoformat()
                if ident not in scores and today <= day <= (now + timedelta(days=3)).date().isoformat():
                    jobs[(day, code, fixture['season'][:4])].add(ident)
    limit = max(0, 3 - len(attempts))
    available = [job for job in sorted(jobs) if ':'.join(job) not in attempts]
    for day, code, season in available[:limit]:
        job = (day, code, season)
        attempts[':'.join(job)] = today
        league = FOOTBALL_ROUTES[code]
        filters = {'date': day, 'league': league, 'season': int(season), 'timezone': 'UTC'}
        try:
            listings = football_request('fixtures', key, status='NS', **filters)['response']
            linked = {}
            fixture_counts = Counter()
            for item in listings:
                meta = item['fixture']
                event = {'home_team': item['teams']['home']['name'], 'away_team': item['teams']['away']['name'],
                         'commence_time': meta['date']}
                when = parse_time(meta['date'])
                if item['league']['id'] != league or when <= now or meta['status']['short'] != 'NS':
                    continue
                fixture = match_fixture(event, code, index[code])
                if fixture and fixture['candidate_key'] in jobs[job]:
                    linked[meta['id']] = fixture, when
                    fixture_counts[fixture['candidate_key']] += 1
            linked = {remote: (fixture, when) for remote, (fixture, when) in linked.items()
                      if fixture_counts[fixture['candidate_key']] == 1}
            if not linked:
                continue
            page = 1
            while page <= 3 and linked:
                odds = football_request('odds', key, page=page, **filters)
                observed = datetime.now(timezone.utc)
                for item in odds['response']:
                    fitted = linked.pop(item['fixture']['id'], None)
                    if fitted is None:
                        continue
                    fixture, kickoff = fitted
                    if not observed < kickoff or parse_time(item['fixture']['date']) != kickoff:
                        continue
                    top3 = football_scores(item, observed)
                    if top3:
                        scores[fixture['candidate_key']] = with_fixture_reference(fixture, kickoff, observed, top3)
                if page >= odds['paging']['total']:
                    break
                page += 1
        except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError) as exc:
            print('API-Football:', code, type(exc).__name__, getattr(exc, 'code', ''), flush=True)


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
            if value.get('version') == CACHE_VERSION:
                return value
        except (OSError, ValueError, AttributeError):
            pass
    return {'version': CACHE_VERSION, 'attempts': {}, 'scores': {}}


def refresh_odds_api(fixtures, key, scores, attempts, now):
    tomorrow = now.astimezone(ICT).date() + timedelta(days=1)
    start = datetime.combine(tomorrow, time.min, ICT).astimezone(timezone.utc)
    end = start + timedelta(days=1)
    index = fixture_index([f for f in fixtures if start <= fixture_kickoff(f) < end], now)
    active, status = odds_api_health(key)
    available = sorted((c for c in index if 'soccer_' + ROUTES[c] in active and attempts.get(c) != tomorrow.isoformat()),
                       key=lambda c: (min(fixture_kickoff(f) for rows in index[c].values() for f in rows), c))
    queried = 0
    for league in available:
        if status['state'] != 'ready':
            break
        sport = 'soccer_' + ROUTES[league]
        try:
            queried += 1
            events, remaining = request_data(sport + '/odds/', key, regions='eu', markets='h2h,totals',
                                             oddsFormat='decimal', commenceTimeFrom=utc_text(start),
                                             commenceTimeTo=utc_text(end - timedelta(seconds=1)))
        except HTTPError as error:
            print('The Odds API:', league, error.code, flush=True)
            failure = odds_api_error(error)
            if failure['state'] in ('exhausted', 'key_required') or error.code == 429:
                status = failure
                break
            continue
        except (OSError, ValueError):
            print('The Odds API unavailable:', league, flush=True)
            continue

        status = quota_status(remaining)
        if events:
            attempts[league] = tomorrow.isoformat()
        observed = datetime.now(timezone.utc)
        linked = []
        for event in events:
            try:
                kickoff = parse_time(event['commence_time'])
                if event['sport_key'] != sport or not start <= kickoff < end or kickoff <= observed:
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
                continue
            try:
                top = event_scores(event, observed)
            except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
                continue
            if top:
                scores[ident] = with_fixture_reference(fixture, kickoff, observed, top)

    print(f'The Odds API {tomorrow} (ICT): {len(index)} scheduled leagues, '
          f'{len(available)} pending routes, {queried} queried, {status["state"]}.', flush=True)
    return status


def refresh(fixtures, key, path, now, *, football_key=None):
    data = load_cache(path)
    ids = {f['candidate_key']: f for f in fixtures if f.get('calendar_kind') not in ('INACTIVE', 'CONFLICT')}
    scores = {ident: row for ident, row in data['scores'].items() if ident in ids
              and parse_time(row['kickoff_utc']) > now
              and now - parse_time(row['observed_utc']) <= CACHE_AGE
              and row['fixture_date'] == ids[ident]['date']
              and row['fixture_clock'] == ids[ident].get('calendar_kickoff_utc')}
    data['scores'] = scores

    if key or football_key:
        try:
            import scipy.optimize  # Keep the regular Pages build usable if trial dependencies fail.
        except ImportError:
            print('Score model unavailable: SciPy', flush=True)
            football_key = None
            fixtures = []
    status = refresh_odds_api(fixtures, key, scores, data['attempts'], now)

    if football_key:
        today = now.date().isoformat()
        football_attempts = {job: stamp for job, stamp in data.get('football_attempts', {}).items() if stamp == today}
        football_fallback(fixture_index(fixtures, now), football_key, scores, football_attempts, now)
        data['football_attempts'] = football_attempts

    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix('.tmp')
        pending.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        pending.replace(path)
    return ({ident: {field: row[field] for field in ('top3', 'observed_utc', 'kickoff_utc')}
             for ident, row in scores.items()}, status)
