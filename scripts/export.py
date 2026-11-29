from __future__ import annotations

import argparse
from hashlib import sha256
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import sys
from urllib.request import urlopen
from goal_margin import score_analysis
from model_comparison import model_comparison

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / 'runtime'
SOURCE = RUNTIME / 'QA_BACAZO' / 'clone' / 'source'
WEB = SOURCE / 'web'
VIETNAM = timezone(timedelta(hours=7))
HOME_FIELDS = ('scope owner_live_view online version source_kind automatic_update fixtures model_predictions '
               'model_league_coverage model_status model_errors sources revision received_local_utc season '
               'calendar_summary team_history history_seasons model_history_quality source_attribution '
               'source_attribution_url model_live_feed_count model_live_feed_configured_count '
               'model_live_feed_missing_count model_open_matchday_enabled model_live_feed_network_authorized '
               'schedule_provider source_build_summary model_history_updates forecast2 odds_api_status').split()
FIXTURE_FIELDS = ('candidate_key league home away date season calendar_kind calendar_kickoff_utc '
                  'calendar_date_ict calendar_time_ict calendar_zone calendar_note source_time_raw source_provider').split()
PREDICTION_FIELDS = ('fixture_id status probabilities_1x2 expected_goals top_scores model '
                     'prematch_forecast qa_analysis_scope').split()
ROW_FIELDS = ('period_id league home away kickoff_utc status reason score90 rank correct_1x2 has_prediction '
              'quality warning_codes prediction_1x2 prediction_probabilities prediction_top3 '
              'prediction2_top3 prediction2_saved_utc prediction2_rank result_sources result_verification').split()


class LiveCaptureUnavailable(RuntimeError):
    pass


class HomeCoverageUnavailable(RuntimeError):
    pass


def select(obj, fields):
    return {key: obj[key] for key in fields if key in obj}


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')


def text_with_changes(text, changes):
    for before, after in changes:
        if text.count(before) != 1:
            raise ValueError(f'Unexpected page template: {before[:100]}')
        text = text.replace(before, after)
    return text


def assemble_history():
    data = SOURCE / 'data'
    archive = data / 'OPENFOOTBALL_74_20230101_20261127.zip'
    if archive.is_file():
        return
    parts = sorted((data / 'openfootball74_parts').glob('*.part'))
    if len(parts) != 26:
        raise RuntimeError('OpenFootball history parts are incomplete')
    pending = archive.with_suffix('.building')
    try:
        with pending.open('wb') as output:
            for path in parts:
                with path.open('rb') as part:
                    shutil.copyfileobj(part, output)
        pending.replace(archive)
    finally:
        pending.unlink(missing_ok=True)


def read_live(review, history_cache=None, *, trial=False):
    assemble_history()
    from candidate.capture_authority_v3 import enable_owner_view
    from owner_live_view import OwnerLiveView
    from bacazo_scoreline import load_default_predictor
    from pages_history import refresh_history

    os.environ['BALL20V2_QA_REVISION_TRANSPORT'] = 'git_https'
    os.environ['BALL20V2_QA_RETROSPECTIVE_DISPLAY'] = '1'
    enable_owner_view()
    now = datetime.now(timezone.utc)
    try:
        predictor = load_default_predictor()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise LiveCaptureUnavailable('Model history is unavailable') from exc
    updates = refresh_history(predictor.history, history_cache, now)
    view = OwnerLiveView('2026-27', predictor=predictor)
    view.step()
    state = view.projection()
    state['model_history_updates'] = updates
    status = state['automatic_update']
    if state['source_kind'] != 'LIVE_CAPTURE' or state['model_status'] not in ('READY', 'PARTIAL_OR_ERROR'):
        raise LiveCaptureUnavailable(f"Capture failed: {status.get('last_error_stage')} {status.get('last_error_code')}")
    state = review.shared_state(state, persist=False)
    if trial:
        try:
            from score_fit import trial_predictor
        except ImportError as exc:
            print(f'Model comparison unavailable: {exc}', flush=True)
        else:
            state['_model_trial_predict'] = trial_predictor(predictor.history)
    return state


def capture_forecast2(review, state, cache_path):
    from market_scores import refresh

    now = datetime.now(timezone.utc)
    fixtures = [fixture for fixture, _, _, _ in review.daily.forecast2_fixtures(state['fixtures'], now)]
    forecasts, state['odds_api_status'] = refresh(
        fixtures, os.environ.get('BACAZO_MARKET_KEY'), cache_path, now,
        football_key=os.environ.get('BACAZO_API_FOOTBALL_KEY'))
    return review.daily.capture_forecast2(state, forecasts)


def write_home(output, state, now):
    home = select(state, HOME_FIELDS)
    home['published_utc'] = now.isoformat(timespec='seconds')
    home['instance'] = 'bacazo-github-pages'
    home['version'] = home['published_utc']
    home['source_attribution'] = 'Nguồn lịch: OpenFootball và open-matchday (phi thương mại)'
    home['source_attribution_url'] = 'https://github.com/oladeeayo/open-matchday'
    home['automatic_update'] = select(state['automatic_update'], ('status',))
    home['sources'] = [select(s, ('league', 'sha256', 'rows', 'provider')) for s in state['sources']]
    home['fixtures'] = [select(f, FIXTURE_FIELDS) for f in state['fixtures']]
    home['team_history'] = [select(h, ('season', 'league', 'date', 'home', 'away', 'source_score',
                                      'status', 'state', 'source_kind', 'official90'))
                            for h in state.get('team_history', [])]
    home['model_predictions'] = []
    coverage = set()
    for p in state['model_predictions']:
        if p.get('status') != 'PREVIEW_ONLY':
            continue
        public = select(p, PREDICTION_FIELDS)
        analysis = score_analysis(p)
        if analysis is not None:
            public['score_matrix_mass'], public['one_goal_win'] = analysis
        warnings = (p.get('data_quality') or {}).get('warnings', [])
        public['data_quality'] = {'warnings': [select(w, ('message',)) for w in warnings]}
        home['model_predictions'].append(public)
        if p.get('prematch_forecast') is not False and p.get('fixture'):
            coverage.add(p['fixture']['league_code'])
    from owner_live_view import CONFIGURED_LEAGUES, SOURCE_TO_MODEL_CODE
    from candidate.open_matchday_adapter import OPEN_MATCHDAY_EXTRA_ROUTES

    public_leagues = {SOURCE_TO_MODEL_CODE.get(code, code) for code in CONFIGURED_LEAGUES}
    public_leagues.update(set(OPEN_MATCHDAY_EXTRA_ROUTES) - {'cn.1', 'fi.1', 'kz.1'})
    if len(public_leagues) != 48:
        raise ValueError('BACAZO Pages competition catalogue has changed')
    idle = {code for code, item in state['model_league_coverage'].items()
            if item['status'] == 'NO_UPCOMING_FIXTURES'}
    missing = sorted(public_leagues - coverage - idle)
    if missing:
        raise HomeCoverageUnavailable(f'No verified forecast coverage for {", ".join(missing)}')
    home['model_public_leagues'] = sorted(public_leagues)
    write_json(output / 'data' / 'state.json', home)
    print(f'{len(public_leagues)} catalogued competitions; '
          f'{len(coverage & public_leagues)} with pre-match forecasts; '
          f'{len(idle & public_leagues)} without upcoming fixtures; '
          f'{len(home["model_predictions"])} display predictions', flush=True)


def read_published_home(url, reason):
    limit = 25 * 1024 * 1024
    with urlopen(url, timeout=20) as response:
        raw = response.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('Published homepage snapshot is too large')
    state = json.loads(raw)
    if (state.get('instance') != 'bacazo-github-pages' or not state.get('published_utc')
            or not state.get('fixtures') or not state.get('model_predictions')):
        raise ValueError('Published homepage snapshot is invalid')
    state.pop('market_scores', None)
    for prediction in state['model_predictions']:
        if 'score_matrix_mass' not in prediction:
            analysis = score_analysis(prediction)
            if analysis is not None:
                prediction['score_matrix_mass'], prediction['one_goal_win'] = analysis
    print(f'{reason}. Keeping homepage from {state["published_utc"]} and updating review separately.', flush=True)
    return state


def write_review(output, review, state, now):
    today = now.astimezone(VIETNAM).date()
    dates = {review.DAY22, review.DAY24, today.isoformat()}
    dates.update(review.daily.review_days())
    for fixture in state['fixtures']:
        day = review.daily.source_date(fixture)
        if day and (today - timedelta(days=59)).isoformat() <= day <= today.isoformat():
            dates.add(day)
    for day in sorted(dates):
        data = review.aggregate_review(f'end={day}&days=1', state, all_rows=True)
        rows = [select(row, ROW_FIELDS) for row in data['rows']]
        write_json(output / 'data' / 'review' / f'{day}.json',
                   {'rows': rows, 'period': data['periods'][0], 'totals': data['totals']})
    write_json(output / 'data' / 'review' / 'index.json',
               {'days': sorted(dates), 'today': today.isoformat(),
                'published_utc': now.isoformat(timespec='seconds')})
    print(f'{len(dates)} dated review snapshots', flush=True)


def write_templates(output, review):
    (output / 'assets').mkdir(parents=True, exist_ok=True)
    (output / 'daily-review').mkdir(exist_ok=True)
    (output / '.nojekyll').touch()
    src = WEB / 'assets'
    shutil.copyfile(src / 'styles.css', output / 'assets' / 'styles.css')
    for path in (ROOT / 'pages').iterdir():
        if path.suffix in ('.js', '.css'):
            shutil.copyfile(path, output / 'assets' / path.name)
    shutil.copyfile(ROOT / 'pages' / 'model-evaluation.json', output / 'data' / 'model-evaluation.json')

    html = text_with_changes((WEB / 'index.html').read_text(encoding='utf-8'), (
        ('href="/daily-review" hidden', 'href="./daily-review/"'),
        ('BACAZO V1 | Ứng viên ngoại tuyến', 'BACAZO V1 | Dự báo bóng đá'),
        ('PC · TEST_ONLY', 'GITHUB PAGES'),
        ('BACAZO V1 – Bản công thức sạch, chưa nạp trận đấu.', 'BACAZO V1 – Dự báo và đối chiếu bóng đá.'),
    ))
    app = text_with_changes((src / 'app.js').read_text(encoding='utf-8'), (
        ("request('/api/state')", "request(new URL('data/state.json',location.href))"),
        ("route==='ket-qua'?'#ket-qua':'/'", "route==='ket-qua'?'#ket-qua':location.pathname"),
        ("textContent='PC · AUTO ONLINE'", "textContent='GITHUB PAGES · AUTO'"),
        ("Chưa kết nối backend cục bộ.", "Đang tải dữ liệu BACAZO…"),
        (" e('p','Giờ nguồn: '+(f.source_time_raw||'Chưa có')+' · '+timeLabel(f),panel,'owner-time-note');",
         " const notes=e('details',null,null,'forecast-disclosure');"
         "e('summary','Giờ nguồn và dữ liệu dự báo',notes);"
         "e('p','Giờ nguồn: '+(f.source_time_raw||'Chưa có')+' · '+timeLabel(f),notes,'owner-time-note');"),
        ("  const warnings=prediction.data_quality?.warnings||[];",
         "  const analysis=e('details',null,panel,'forecast-disclosure');"
         "e('summary','Phân tích tỷ số sau 90 phút',analysis);"
         "analysis.addEventListener('toggle',()=>{"
         "if(analysis.open&&!analysis.querySelector('.score-analysis'))window.bacazoScoreAnalysis?.(analysis,prediction,e);});\n"
         "  const warnings=prediction.data_quality?.warnings||[];"),
        ("warnings.map(x=>x.message).join(' '),panel,'muted'",
         "warnings.map(x=>x.message).join(' '),notes,'muted'"),
        ("+' trận.',panel,'muted');",
         "+' trận.',notes,'muted');"),
        (" e('p','Một mô hình Poisson độc lập tạo đồng thời xác suất 1X2 và Top 3 tỷ số. Đây là dự báo xem trước, chưa khóa chính thức.',panel,'muted');",
         " panel.append(notes);"),
        ("const reason=e('div',null,panel,'reason-box')",
         "const reason=e('div',null,notes,'reason-box')"),
        (" const form=e('section',null,panel,'owner-form');e('h2','Phong độ 5 trận gần nhất',form);",
         " const formDetails=e('details',null,panel,'forecast-disclosure');"
         "e('summary','Phong độ 5 trận gần nhất',formDetails);"
         "const form=e('section',null,formDetails,'owner-form');"),
        ("right=e('div',null,grid);",
         "comparison=e('section',null,grid,'panel poisson-forecast'),right=e('div',null,grid,'owner-match-detail');\n"
         " const renderPoisson=window.bacazoPoissonForecast;\n"
         " comparison.hidden=typeof renderPoisson!=='function';\n"
         " grid.classList.toggle('has-poisson-forecast',!comparison.hidden);"),
        ("  const body=e('tbody',null,t);\n  for(const f of rows){",
         "  const body=e('tbody',null,t),rowViews=new Map();\n"
         "  let activeRow=selected;\n"
         "  const renderSelection=fixture=>{comparison.replaceChildren();right.replaceChildren();"
         "if(!comparison.hidden)renderPoisson(comparison,fixture,state.forecast2?.[fixture?.candidate_key],e,state.odds_api_status);"
         "ownerHistoryDetail(right,fixture,ictDay());};\n"
         "  const setSelected=(fixture,active)=>{const row=rowViews.get(fixture);"
         "if(!row)return;row.tr.classList.toggle('owner-selected',active);"
         "row.scoreRow.classList.toggle('owner-scoreline-row-selected',active);"
         "row.button.setAttribute('aria-pressed',String(active));};\n"
         "  for(const f of rows){"),
        ("const update=(focusKey=null)=>{left.replaceChildren();right.replaceChildren();",
         "const update=(focusKey=null)=>{left.replaceChildren();"),
        ("b.onclick=()=>{ownerFixture=f.candidate_key;update();};",
         "b.onclick=()=>{if(activeRow===f)return;setSelected(activeRow,false);"
         "ownerFixture=f.candidate_key;activeRow=f;setSelected(f,true);renderSelection(f);};"),
        ("scoreCell.colSpan=6;\n   const scoreSummary",
         "scoreCell.colSpan=6;rowViews.set(f,{tr,scoreRow,button:b});\n   const scoreSummary"),
        ("ownerHistoryDetail(right,selected,ictDay());if(focus)focus.focus();",
         "renderSelection(selected);if(focus)focus.focus();"),
        ("coverage[code]?.live_fixture_feed&&coverage[code]?.predicted_fixtures>0",
         "(state.model_public_leagues?state.model_public_leagues.includes(code):(coverage[code]?.live_fixture_feed&&coverage[code]?.predicted_fixtures>0))"),
        ("Nguồn lịch sử được pin SHA-256 theo hai ZIP gốc; dữ liệu lịch sử không đồng nghĩa lịch thi đấu live.",
         "Lịch sử gốc được kiểm tra SHA-256 và bổ sung kết quả đã kết thúc từ nguồn được ghi bên dưới."),
        ("'BACAZO SCORELINE-01 · Phạm vi lịch sử 20 giải'",
         "'BACAZO SCORELINE-01 · Phạm vi '+(state.model_public_leagues?.length||20)+' giải'"),
        (" const coverageRows=Object.entries(coverage)",
         " const historySources=new Map(Object.values(state.model_history_updates||{}).map(item=>[item.source,item]));\n"
         " for(const {source,license,url} of historySources.values()){"
         "const credit=e('a','Lịch sử: '+source+' ('+license+')',e('p',null,scorelineCard));"
         "credit.href=url;credit.target='_blank';credit.rel='noopener noreferrer';}\n const coverageRows=Object.entries(coverage)"
         ".filter(([code])=>!state.model_public_leagues||state.model_public_leagues.includes(code))"),
        ("function ownerBottomInfo(target,range,panel,hs){",
         "function pagesLeagueCoverage(){"
         "const codes=state.model_public_leagues||Object.keys(state.model_league_coverage||{});"
         "const coverage=codes.map(code=>state.model_league_coverage?.[code]||{});"
         "const available=coverage.filter(item=>item.live_fixture_feed).length;"
         "const configured=coverage.filter(item=>item.feed_configured).length;"
         "return {available,configured,total:codes.length};}\n"
         "function ownerBottomInfo(target,range,panel,hs){"),
        (" e('p','Route đang bật: '+(state.model_live_feed_count||0)+'/20 · Có nguồn được cấu hình: '+(state.model_live_feed_configured_count||0)+'/20 · Chưa có nguồn: '+(state.model_live_feed_missing_count||0)+' · '+(state.model_status||'WAIT_LIVE_SOURCE'),scorelineCard);",
         " const feeds=pagesLeagueCoverage();"
         "e('p','Có lịch: '+feeds.available+'/'+feeds.total+' giải · Có nguồn được cấu hình: '+feeds.configured+'/'+feeds.total+' giải',scorelineCard);"),
        ("e('h3','Nguồn lịch: '+(state.model_live_feed_count||0)+'/20 route bật · '+(state.model_live_feed_configured_count||0)+'/20 có cấu hình — mùa '+state.season,panel);",
         "e('h3','Nguồn lịch · Mùa '+state.season,panel);"),
        (" const configured=(Array.isArray(u?.configured_leagues)?u.configured_leagues.length:(state.model_live_feed_configured_count||0));\n"
         " const liveCount=state.source_kind==='LIVE_CAPTURE'?sourceRows.length:0;\n"
         " e('p','Độ phủ lịch thực nhận: '+liveCount+'/'+configured+' giải nguồn đã cấu hình'+(archive?' · bản ZIP dự phòng: '+sourceRows.length+' giải (không phải live)':'')+'. Không quy đổi số giải thành số trận; trận phải lấy từ batch nguồn.',panel);",
         " const feeds=pagesLeagueCoverage();"
         "e('p','Độ phủ lịch thực nhận: '+feeds.available+'/'+feeds.configured+' giải đã cấu hình.',panel);"),
        ("},5000);", "},300000);"),
    ))
    # Keep the original asset URLs for already cached pages. The current home
    # ships its scripts and styles together so a browser cannot mix UI revisions.
    assets = output / 'assets'
    (assets / 'app.js').write_text(app, encoding='utf-8')
    styles = '\n'.join((assets / name).read_text(encoding='utf-8')
                       for name in ('styles.css', 'score-analysis.css', 'forecast-column.css'))
    scripts = '\n;\n'.join((assets / name).read_text(encoding='utf-8')
                           for name in ('goal-margin.js', 'poisson-forecast.js', 'app.js'))
    if '</style' in styles.casefold() or '</script' in scripts.casefold():
        raise ValueError('Homepage asset contains an HTML closing tag')
    html = text_with_changes(html, (
        ('<link rel="stylesheet" href="assets/styles.css">', f'<style>\n{styles}\n</style>'),
        ('  <script src="assets/app.js" defer></script>\n', ''),
        ('</body>', f'<script>\n{scripts}\n</script>\n</body>'),
    ))
    (output / 'index.html').write_text(html, encoding='utf-8')

    html = review.review_html().decode('utf-8')
    html = text_with_changes(html, (
        ('href="/assets/styles.css"', 'href="../assets/styles.css"'),
        ('href="/assets/daily-review-compact.css"', 'href="../assets/daily-review-compact.css"'),
        ('<script defer src="/assets/daily-review.js"></script>',
         '<script defer src="../assets/pages-review.js"></script><script defer src="../assets/daily-review.js"></script>'),
        ('href="/"', 'href="../"'),
        ('href="/daily-review"', 'href="./"'),
        ('href="/#ket-qua"', 'href="../#ket-qua"'),
        ('PC · OWNER LIVE', 'GITHUB PAGES · AUTO'),
        ('Thống kê đối chiếu cục bộ', 'Thống kê đối chiếu'),
    ))
    js = review.review_js().decode('utf-8')
    js = text_with_changes(js, (
        ("const r=await fetch('/api/daily-review?'+q,{headers:{'X-Bacazo-Token':t},cache:'no-store'});if(!r.ok)throw Error('READ_FAILED');return r.json();",
         'return window.bacazoReview.read(q);'),
        ("const state=await fetch('/api/daily-review/session',{cache:'no-store'});if(!state.ok)throw Error();const s=await state.json();if(!s.online||!s.instance)throw Error();",
         "const s={instance:'pages'};"),
        ('Không thể đọc DAILY REVIEW: kiểm tra quyền Owner, kho SQLite và tình trạng WebApp.',
         'Không thể tải dữ liệu Đối chiếu. Anh thử tải lại trang.'),
    ))
    # Publish immutable URLs so a previously opened review cannot mix JS and CSS versions.
    review_assets = {'daily-review.js': js.encode('utf-8'),
                     'daily-review-compact.css': review.REVIEW_CSS.read_bytes()}
    for name, content in review_assets.items():
        original = Path(name)
        (assets / name).write_bytes(content)
        versioned = f'{original.stem}-{sha256(content).hexdigest()[:12]}{original.suffix}'
        (assets / versioned).write_bytes(content)
        html = text_with_changes(html, ((f'../assets/{name}', f'../assets/{versioned}'),))
    (output / 'daily-review' / 'index.html').write_text(html, encoding='utf-8')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    parser.add_argument('--state-file', type=Path)
    parser.add_argument('--trace-files', type=Path)
    parser.add_argument('--previous-home-url')
    parser.add_argument('--history-cache', type=Path)
    parser.add_argument('--trial-model', action='store_true')
    parser.add_argument('--market-cache', type=Path)
    args = parser.parse_args()
    files = set()
    if args.trace_files:
        def record(event, event_args):
            if event != 'open' or not isinstance(event_args[0], str):
                return
            path = Path(event_args[0]).absolute()
            if path.is_relative_to(RUNTIME) and path.is_file() and '__pycache__' not in path.parts:
                files.add(path.relative_to(RUNTIME).as_posix())

        sys.addaudithook(record)
    sys.path[:0] = [str(RUNTIME), str(SOURCE), str(SOURCE / 'baseline')]
    import CHAY_WEB_TONG_HOP_23AB as review

    try:
        previous_home = None
        if args.state_file:
            state = json.loads(args.state_file.read_text(encoding='utf-8'))
        else:
            try:
                state = read_live(review, args.history_cache, trial=args.trial_model)
            except LiveCaptureUnavailable as exc:
                if not args.previous_home_url:
                    raise
                state = previous_home = read_published_home(args.previous_home_url, exc)
                if args.market_cache is not None:
                    from market_scores import odds_api_health

                    _, state['odds_api_status'] = odds_api_health(os.environ.get('BACAZO_MARKET_KEY'))
            else:
                trial_predict = state.pop('_model_trial_predict', None)
                print('Review capture:', review.daily.capture(state, trial_predict=trial_predict), flush=True)
                if args.market_cache is not None:
                    print('Second score predictions saved:', capture_forecast2(review, state, args.market_cache),
                          flush=True)
            # The cloud process starts fresh each hour, so rotate the pending date window by time.
            now = datetime.now(timezone.utc)
            review.daily._COLLECT_TURN = int(now.timestamp() // 3600)
            result = review.daily.collect(at=now)
            print('Review collection:', {key: result[key] for key in ('new_results', 'attempted', 'pending')}, flush=True)
            if result['provider_errors']:
                print('Review provider errors:', result['provider_errors'][:20], flush=True)
        now = datetime.now(timezone.utc)
        if previous_home is None:
            state['forecast2'] = review.daily.forecast2_for_home(state['fixtures'], now)
            try:
                write_home(args.output, state, now)
            except HomeCoverageUnavailable as exc:
                if not args.previous_home_url:
                    raise
                previous_home = read_published_home(args.previous_home_url, exc)
        if previous_home is not None:
            previous_home['forecast2'] = review.daily.forecast2_for_home(previous_home['fixtures'], now)
            if 'odds_api_status' in state:
                previous_home['odds_api_status'] = state['odds_api_status']
            write_json(args.output / 'data' / 'state.json', previous_home)
        write_review(args.output, review, state, now)
        comparison = model_comparison(review.daily)
        comparison['published_utc'] = now.isoformat(timespec='seconds')
        write_json(args.output / 'data' / 'model-comparison.json', comparison)
        print('Paired model forecasts:', comparison['overall']['paired'], flush=True)
        write_templates(args.output, review)
    finally:
        if args.trace_files:
            args.trace_files.write_text('\n'.join(sorted(files)) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
