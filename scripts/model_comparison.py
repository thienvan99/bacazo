"""Summarize paired pre-match forecasts against the existing review ledger."""
from collections import defaultdict
from math import log

OUTCOMES = ('home_win', 'draw', 'away_win')
TRIAL_ID = 'dixon-coles-mle-270-10-v1'


def model_comparison(daily):
    groups = defaultdict(lambda: {'paired': 0, 'pending': 0, 'excluded': 0, 'scored': 0, 'r41_fallback': 0,
                                 'r41': [0, 0, 0.0, 0.0], 'trial': [0, 0, 0.0, 0.0]})
    market = {'paired': 0, 'pending': 0, 'excluded': 0, 'scored': 0, 'r41_top3': 0, 'market_top3': 0}
    secondary = {'paired': 0, 'pending': 0, 'excluded': 0, 'scored': 0, 'r41_top3': 0, 'forecast2_top3': 0}
    for day in daily.review_days():
        for forecast, result in daily.review_evidence(day):
            if forecast.get('forecast2'):
                secondary['paired'] += 1
                if not forecast['forecast2_pre_match_valid']:
                    secondary['excluded'] += 1
                elif result and result.get('score90') is not None:
                    score = result['score90']
                    secondary['scored'] += 1
                    secondary['r41_top3'] += any(score == [s['home_goals'], s['away_goals']]
                                                 for s in forecast['top_scores'])
                    secondary['forecast2_top3'] += score in forecast['forecast2']['top3']
                else:
                    secondary['pending'] += 1
            alternative = forecast.get('market_scores')
            if alternative:
                market['paired'] += 1
                if not forecast['pre_match_valid']:
                    market['excluded'] += 1
                elif result and result.get('score90') is not None:
                    score = result['score90']
                    market['scored'] += 1
                    market['r41_top3'] += any(score == [s['home_goals'], s['away_goals']]
                                              for s in forecast['top_scores'])
                    market['market_top3'] += score in alternative['top3']
                else:
                    market['pending'] += 1
            trial = forecast.get('model_trial')
            if not trial or trial['model_id'] != TRIAL_ID:
                continue
            group = groups[forecast['league_code']]
            group['paired'] += 1
            group['r41_fallback'] += trial.get('r41_fallback', False)
            if not forecast['pre_match_valid']:
                group['excluded'] += 1
                continue
            if result is None or result.get('score90') is None:
                group['pending'] += 1
                continue
            group['scored'] += 1
            hg, ag = result['score90']
            actual = OUTCOMES[0 if hg > ag else 2 if hg < ag else 1]
            original_top = [[item['home_goals'], item['away_goals']] for item in forecast['top_scores']]
            for result_key, prediction, top in (
                    ('r41', forecast['probabilities_1x2'], original_top),
                    ('trial', trial['probabilities_1x2'], trial['top3'])):
                totals = group[result_key]
                totals[0] += max(OUTCOMES, key=prediction.__getitem__) == actual
                totals[1] += [hg, ag] in top
                totals[2] += sum((prediction[k] - (k == actual)) ** 2 for k in OUTCOMES)
                totals[3] -= log(max(prediction[actual], 1e-15))

    def summarize(group):
        n = group['scored']
        return {
            **{key: group[key] for key in ('paired', 'scored', 'pending', 'excluded', 'r41_fallback')},
            **{key: dict(zip(('accuracy', 'top3_score', 'brier', 'log_loss_1x2'),
                            [value / n for value in group[key]] if n else [None] * 4))
               for key in ('r41', 'trial')},
        }

    overall = {key: sum(g[key] for g in groups.values()) for key in ('paired', 'scored', 'pending', 'excluded', 'r41_fallback')}
    for key in ('r41', 'trial'):
        overall[key] = [sum(g[key][i] for g in groups.values()) for i in range(4)]
    return {'trial_model': TRIAL_ID, 'overall': summarize(overall), 'market_score_top3': market,
            'second_score_top3': secondary,
            'by_league': {code: summarize(group) for code, group in sorted(groups.items())}}
