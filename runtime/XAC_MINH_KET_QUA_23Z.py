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
               'de':'4331','fr':'4334','en.2':'4329'}
SDB_BASE = 'https://www.thesportsdb.com/api/v1/json/123/eventsday.php'
ESPN_BASE = 'https://site.api.espn.com/apis/site/v2/sports/soccer/'


def resolve(forecasts, qa, espn_codes, fetch=None, at=None):
    """Return ({fixture_id: immutable QA candidate}, errors) with explicit evidence.

    Rejects any conflicting provider score, duplicate ESPN match, malformed ESPN
    event, unconfirmed final status, early match, or lack of SDB HTTP_JSON_OK.
    The ESPN-only fallback is intentionally delayed to kickoff+170min.
    """
    at = at or datetime.now(timezone.utc)
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError('NAIVE_CHECK_CLOCK')
    old = qa.old
    urls={}
    metadata={}
    for p in forecasts:
        kick=old.parse_utc(p['kickoff_utc'])
        if at<kick+timedelta(minutes=110):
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
                if not isinstance(data,dict) or not isinstance(data.get('events'),(list,type(None))):
                    raise ValueError('INVALID_PROVIDER_JSON')
                outputs[key]=data
            except (OSError,ValueError,TimeoutError,TypeError,KeyError) as exc:
                errors.append({'provider':key[0],'route':key[1],'date':key[2],
                               'reason':type(exc).__name__})
    verified={}
    for p in forecasts:
        kick=old.parse_utc(p['kickoff_utc'])
        if at<kick+timedelta(minutes=110):continue
        league=espn_codes.get(p['league_code'])
        if not league:continue
        key=('ESPN',league,kick.strftime('%Y%m%d'))
        data=outputs.get(key)
        if not data:continue
        matches=[]
        for event in data.get('events') or []:
            score=qa.guess_espn(p,event)
            if score is not None:
                matches.append((score,str(event.get('id',''))))
        if len(matches)!=1:continue  # require uniquely identifiable ESPN fixture
        score,event_id=matches[0]
        others=[];seen_ids=set();successful_sdb=0;unresolved_sdb_identity=False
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
                    if s is None:continue
                    identifier=str(event.get('idEvent') or '') or (event.get('strHomeTeam',''),event.get('strAwayTeam',''),event.get('strTimestamp',''))
                    if identifier in seen_ids:continue
                    seen_ids.add(identifier)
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
        elif successful_sdb and not unresolved_sdb_identity and event_id.isdecimal() and at>=kick+timedelta(minutes=170):
            verified[p['fixture_id']]={'score90':score,'verification':ESPN_SINGLE,
                'source_refs':[espn_ref],
                'secondary_evidence':{'provider':'TheSportsDB',
                    'status':'HTTP_JSON_OK_FIXTURE_NOT_FOUND','queries_ok':successful_sdb,
                    'reason':'Free day endpoint may return only three events'}}
    return verified,errors
