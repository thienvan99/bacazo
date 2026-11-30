# -*- coding: utf-8 -*-
"""R41 QA-only result collector: strict ESPN full-time with transparent fallback.

TWO sources if ESPN and TheSportsDB match; ESPN-only QA evidence *only*
when TheSportsDB returned successful JSON but did not contain the fixture.
Not eligible for B6 admission. Never fabricate a second source or a score.
"""
from __future__ import annotations
import concurrent.futures
from datetime import datetime, timedelta, timezone

ESPN_SINGLE = 'ESPN_FINAL90_SDB_NOT_FOUND_QA'
TWO_SOURCES = 'TWO_INDEPENDENT_PUBLIC_SOURCES'
# IDs from public TheSportsDB league catalogue; opt-in per league, no guessed IDs.
SDB_LEAGUES = {'en':'4328','es':'4335','it':'4332','es.2':'4400','fr.2':'4401','tr.1':'4339',
               'de':'4331','fr':'4334','en.2':'4329','ch.1':'4675'}
SDB_BASE = 'https://www.thesportsdb.com/api/v1/json/123/eventsday.php'
ESPN_BASE = 'https://site.api.espn.com/apis/site/v2/sports/soccer/'
LEAGUE_API = 'https://fantasy.premierleague.com/api/'


def espn_url(route, day):
    return ESPN_BASE+route+'/scoreboard?dates='+day.strftime('%Y%m%d')


def corrected_kickoff(forecast, qa, route, fetch, previous=None):
    """Reconcile reference clocks using a unique same-season, same-league ESPN fixture."""
    booked=qa.old.parse_utc(forecast['kickoff_utc'])
    candidates={}
    for offset in (0,-1,1):
        date=booked.date()+timedelta(days=offset)
        try:
            source=fetch(espn_url(route,date))
            events=source.get('events')
            if not isinstance(events,list):
                return None
        except (OSError,ValueError,TypeError,AttributeError,KeyError):
            return None
        for event in events:
            matched=qa.espn_fixture(forecast,event)
            if matched is None:
                continue
            stamp,_=matched
            event_id=str(event.get('id',''))
            season=event.get('season')
            status=(event.get('status') or {}).get('type') or {}
            if (not event_id.isdecimal() or stamp.date()!=date or not isinstance(season,dict)
                    or str(season.get('year'))!=forecast['season'][:4]
                    or status.get('name') in ('STATUS_CANCELED','STATUS_POSTPONED')
                    or abs(stamp-booked)>timedelta(hours=36)):
                continue
            if previous and event_id!=previous['event_id']:
                continue
            candidates[event_id]=stamp
        if offset==0 and not previous and len(candidates)==1:
            stamp=next(iter(candidates.values()))
            saved=qa.old.parse_utc(forecast['computed_utc'])
            if (abs(stamp-booked)<=timedelta(minutes=20) and saved<stamp
                    and stamp.astimezone(qa.ICT).date()==booked.astimezone(qa.ICT).date()):
                return None
    if len(candidates)!=1:
        return None
    event_id,stamp=next(iter(candidates.items()))
    return {'kickoff_utc':qa.z(stamp),'event_id':event_id,'source_url':espn_url(route,stamp.date())}


def league_result(forecast, qa, fetch):
    """Corroborate ESPN full time using the league's own 90-minute score feed."""
    teams={entry['id']:entry['name'] for entry in fetch(LEAGUE_API+'bootstrap-static/')['teams']}
    kickoff=qa.old.parse_utc(forecast['kickoff_utc'])
    matches=[]
    for match in fetch(LEAGUE_API+'fixtures/'):
        if not match.get('started') or match.get('minutes')!=90:
            continue
        if match.get('finished') is not True and match.get('finished_provisional') is not True:
            continue
        score=[match.get('team_h_score'),match.get('team_a_score')]
        if not all(type(value) is int and 0<=value<=100 for value in score):
            continue
        stamp=qa.old.parse_utc(match['kickoff_time'])
        if (abs(stamp-kickoff)<=timedelta(minutes=20)
                and qa.name_ok(teams[match['team_h']],forecast['home'],'en')
                and qa.name_ok(teams[match['team_a']],forecast['away'],'en')):
            matches.append((score,str(match['id'])))
    if len(matches)==1:
        return matches[0]
    return None


def swiss_result(forecast, qa, events, sdb_url, feed, at):
    """Cross-check a Swiss league final with the independent Soccerway result file."""
    kick = qa.old.parse_utc(forecast['kickoff_utc'])
    saved = qa.old.parse_utc(forecast['computed_utc'])
    season = forecast['season'][:4] + '-20' + forecast['season'][-2:]
    finals = []
    for event in events:
        ident = str(event.get('idEvent') or '')
        if (event.get('strSport') != 'Soccer' or str(event.get('idLeague')) != SDB_LEAGUES['ch.1']
                or event.get('strSeason') != season or not ident.isdecimal()):
            continue
        score = qa.guess_sdb(forecast, event)
        if score is not None:
            finals.append((ident, qa.sdb_kickoff(event), score))
    if len(finals) != 1:
        return None, len(finals) > 1
    ident, stamp, score = finals[0]
    if (saved >= stamp or at < stamp + timedelta(minutes=110)
            or stamp.astimezone(qa.ICT).date() != kick.astimezone(qa.ICT).date()):
        return None, False
    url, rows = feed
    matches = [row for row in rows if row['date'] == stamp.date().isoformat()
               and qa.name_ok(row['home'], forecast['home'], 'ch.1')
               and qa.name_ok(row['away'], forecast['away'], 'ch.1')]
    if len(matches) != 1 or matches[0]['source_score'] != score:
        return None, bool(matches)
    return {'score90': score, 'verification': TWO_SOURCES, 'verified_kickoff_utc': qa.z(stamp),
            'source_refs': [
                {'name': 'TheSportsDB', 'url': sdb_url, 'event_id': ident},
                {'name': 'OpenMatchday', 'url': url, 'upstream': 'soccerway',
                 'event_id': str(matches[0]['source_ref']['row_index'])},
            ]}, False


def resolve(forecasts, qa, espn_codes, fetch=None, at=None, *, swiss_results=None):
    """Return ({fixture_id: immutable QA candidate}, errors) with explicit evidence.

    ESPN-only evidence still requires a successful TheSportsDB lookup and a
    170-minute delay. Swiss scores require agreement from both Swiss feeds.
    """
    at = at or datetime.now(timezone.utc)
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError('NAIVE_CHECK_CLOCK')
    old = qa.old
    urls={}
    for p in forecasts:
        kick=old.parse_utc(p['kickoff_utc'])
        if at<kick+timedelta(minutes=110):
            continue
        if swiss_results is not None and p['league_code']=='ch.1':
            day=kick.date().isoformat()
            urls[('SDB',SDB_LEAGUES['ch.1'],day)]=SDB_BASE+'?d='+day+'&l='+SDB_LEAGUES['ch.1']
            continue
        league=espn_codes.get(p['league_code'])
        if not league:continue
        day=kick.strftime('%Y%m%d')
        urls[('ESPN',league,day)]=ESPN_BASE+league+'/scoreboard?dates='+day
        sdbleague=SDB_LEAGUES.get(p['league_code'])
        # Date-filtered, league-specific calls reduce the 3-row free API cap.
        # Day-global calls remain a fallback if league ID not covered.
        # Normal fixtures need only their UTC calendar date. Add the nearest
        # adjacent day near midnight to tolerate a provider-local date label.
        offsets=[0]
        if kick.hour<3:offsets.append(-1)
        if kick.hour>=21:offsets.append(1)
        for offset in offsets:
            d=(kick.date()+timedelta(days=offset)).isoformat()
            urls[('SDB','global',d)]=SDB_BASE+'?d='+d+'&s=Soccer'
            if sdbleague:
                urls[('SDB',sdbleague,d)]=SDB_BASE+'?d='+d+'&l='+sdbleague
    if len(urls)>85:
        return {},[{'reason':'QUERY_CAP','count':len(urls)}]
    outputs={};errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        tasks={pool.submit(qa.read_json_https,url,8,fetch):key for key,url in urls.items()}
        for task,key in tasks.items():
            try:
                data=task.result()
                if (not isinstance(data,dict) or 'events' not in data
                        or not isinstance(data['events'],(list,type(None)))
                        or any(not isinstance(event,dict) for event in (data['events'] or []))):
                    raise ValueError('INVALID_PROVIDER_JSON')
                outputs[key]=data
            except (OSError,ValueError,TimeoutError,TypeError,KeyError) as exc:
                errors.append({'provider':key[0],'route':key[1],'date':key[2],
                               'reason':type(exc).__name__})
    swiss_feed=None
    if swiss_results is not None and any(key[:2]==('SDB',SDB_LEAGUES['ch.1']) and data.get('events')
                                         for key,data in outputs.items()):
        try:
            swiss_feed=swiss_results()
        except (OSError,ValueError,TypeError,KeyError) as exc:
            errors.append({'provider':'OpenMatchday','route':'ch.1','reason':type(exc).__name__})
    verified={}
    for p in forecasts:
        kick=old.parse_utc(p['kickoff_utc'])
        if at<kick+timedelta(minutes=110):continue
        if swiss_results is not None and p['league_code']=='ch.1':
            key=('SDB',SDB_LEAGUES['ch.1'],kick.date().isoformat())
            if swiss_feed is not None and key in outputs:
                item, conflict=swiss_result(p,qa,outputs[key].get('events') or [],urls[key],swiss_feed,at)
                if item is not None:
                    verified[p['fixture_id']]=item
                if conflict:
                    errors.append({'reason':'PROVIDER_SCORE_CONFLICT_OR_AMBIGUOUS','fixture_id':p['fixture_id']})
            continue
        league=espn_codes.get(p['league_code'])
        if not league:continue
        key=('ESPN',league,kick.strftime('%Y%m%d'))
        data=outputs.get(key)
        if not data:continue
        matches=[]
        for event in data.get('events') or []:
            if p.get('espn_event_id') and str(event.get('id',''))!=p['espn_event_id']:
                continue
            score=qa.guess_espn(p,event)
            if score is not None:
                matches.append((score,str(event.get('id',''))))
        if len(matches)!=1:continue  # require uniquely identifiable ESPN fixture
        score,event_id=matches[0]
        others=[];seen_scores=set();successful_sdb=0;unresolved_sdb_identity=False
        offsets=[0]
        if kick.hour<3:offsets.append(-1)
        if kick.hour>=21:offsets.append(1)
        for offset in offsets:
            d=(kick.date()+timedelta(days=offset)).isoformat()
            for route in ('global', SDB_LEAGUES.get(p['league_code'])):
                if route is None:continue
                k=('SDB',route,d)
                resp=outputs.get(k)
                if resp is None:continue
                successful_sdb+=1
                for event in resp.get('events') or []:
                    expected_league = SDB_LEAGUES.get(p['league_code'])
                    provider_league = event.get('idLeague')
                    if expected_league and provider_league and str(provider_league) != expected_league:
                        continue
                    if event.get('strSport') not in (None,'Soccer'):
                        continue
                    # If SDB recognizes the same fixture but has not confirmed
                    # FINAL, we must NOT label it 'fixture not found'.
                    try:
                        code=p.get('league_code')
                        same_teams=qa.name_ok(event['strHomeTeam'],p['home'],code) and qa.name_ok(event['strAwayTeam'],p['away'],code)
                        stamp=qa.sdb_kickoff(event)
                        if same_teams and (stamp is None or abs((stamp-kick).total_seconds())<=1200):
                            unresolved_sdb_identity=True
                    except (TypeError,ValueError,KeyError):
                        pass
                    s=qa.guess_sdb(p,event)
                    if s is None or (expected_league and not provider_league):continue
                    identifier=str(event.get('idEvent') or '') or (event.get('strHomeTeam',''),event.get('strAwayTeam',''),event.get('strTimestamp',''))
                    reading = (identifier, tuple(s))
                    if reading in seen_scores:continue
                    seen_scores.add(reading)
                    others.append((s,urls[k],str(event.get('idEvent',''))))
        espn_ref={'name':'ESPN','url':urls[key],'event_id':event_id}
        if others:
            if len(others)!=1 or others[0][0]!=score:
                # Never silently fall back on provider conflict or ambiguity.
                errors.append({'reason':'PROVIDER_SCORE_CONFLICT_OR_AMBIGUOUS','fixture_id':p['fixture_id']})
                continue
            verified[p['fixture_id']]={'score90':score,'verification':TWO_SOURCES,
                'source_refs':[espn_ref,{'name':'TheSportsDB','url':others[0][1],
                                        'event_id':others[0][2]}]}
            continue
        if p['league_code']=='en' and p.get('kickoff_status'):
            try:
                league=league_result(p,qa,fetch or qa.read_json_https)
            except (OSError,ValueError,TypeError,AttributeError,KeyError) as exc:
                league=None
                errors.append({'provider':'Premier League','reason':type(exc).__name__})
            if league:
                league_score,league_id=league
                if league_score==score:
                    verified[p['fixture_id']]={'score90':score,'verification':TWO_SOURCES,
                        'source_refs':[espn_ref,{'name':'Premier League','url':LEAGUE_API+'fixtures/',
                                                'event_id':league_id}]}
                else:
                    errors.append({'reason':'PROVIDER_SCORE_CONFLICT_OR_AMBIGUOUS','fixture_id':p['fixture_id']})
                continue
        if successful_sdb and not unresolved_sdb_identity and event_id.isdecimal() and at>=kick+timedelta(minutes=170):
            verified[p['fixture_id']]={'score90':score,'verification':ESPN_SINGLE,
                'source_refs':[espn_ref],
                'secondary_evidence':{'provider':'TheSportsDB',
                    'status':'HTTP_JSON_OK_FIXTURE_NOT_FOUND','queries_ok':successful_sdb,
                    'reason':'Free day endpoint may return only three events'}}
    return verified,errors
