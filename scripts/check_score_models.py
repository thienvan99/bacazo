"""Compare score distributions on BACAZO fixtures in chronological order.

Run locally with NumPy and SciPy. Install these dependencies before running this comparison.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sys

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.special import gammaln, xlogy
from scipy.stats import poisson

from export import SOURCE, assemble_history
sys.path[:0] = [str(SOURCE), str(SOURCE / 'baseline')]
from bacazo_scoreline import load_default_predictor
from bacazo_scoreline.engine import RHO
from bacazo_scoreline.history import normalize_team_name
from candidate.open_matchday_adapter import OPEN_MATCHDAY_EXTRA_ROUTES
from owner_live_view import CONFIGURED_LEAGUES, SOURCE_TO_MODEL_CODE
from pages_history import refresh_history
from score_fit import fit_prediction, fit_strength, low_score_coefficients, training_block

VALIDATION_START = date(2024, 7, 1)
HOLDOUT_START = date(2025, 1, 1)
OUTCOMES = ('home_win', 'draw', 'away_win')
PARAMETERS = ((270, 10), (540, 10), (540, 20))
GRID = np.arange(41)
WIN_HOME = GRID[:, None] > GRID
WIN_AWAY = WIN_HOME.T


def measure(rates, goals, *, shared=0.0):
    home, away, rho = rates.T
    goals_home, goals_away = goals.T
    if shared:
        common = shared * np.minimum(home, away)
        first = poisson.pmf(GRID, (home - common)[:, None])
        second = poisson.pmf(GRID, (away - common)[:, None])
        together = poisson.pmf(GRID, common[:, None])
        matrix = np.zeros((len(home), len(GRID), len(GRID)))
        for k in range(len(GRID)):
            length = len(GRID) - k
            matrix[:, k:, k:] += together[:, k, None, None] * first[:, :length, None] * second[:, None, :length]
    else:
        first = poisson.pmf(GRID, home[:, None])
        second = poisson.pmf(GRID, away[:, None])
        matrix = first[:, :, None] * second[:, None, :]
        delta = -rho * home * away * matrix[:, 0, 0]
        matrix[:, 0, 0] += delta
        matrix[:, 1, 1] += delta
        matrix[:, 1, 0] -= delta
        matrix[:, 0, 1] -= delta
    mass = matrix.sum(axis=(1, 2))
    if np.any(matrix < 0) or np.max(np.abs(mass - 1)) > 1e-10:
        raise ValueError('Invalid score mass')
    matrix /= mass[:, None, None]
    prediction = np.stack((matrix[:, WIN_HOME].sum(axis=1), np.einsum('nii->n', matrix),
                           matrix[:, WIN_AWAY].sum(axis=1)), axis=1)
    actual = np.where(goals_home > goals_away, 0, np.where(goals_home == goals_away, 1, 2))
    idx = np.arange(len(actual))
    goals_mass = matrix[idx, goals_home, goals_away]
    flat = matrix.reshape(len(actual), -1)
    top = np.argsort(-flat, axis=1, kind='stable')[:, :3]
    exact_index = goals_home * len(GRID) + goals_away
    return np.stack((prediction.argmax(axis=1) == actual, -np.log(prediction[idx, actual]),
                     ((prediction - np.eye(3)[actual])**2).sum(axis=1),
                     -np.log(goals_mass), (top == exact_index[:, None]).any(axis=1),
                     (abs(home - goals_home) + abs(away - goals_away)) / 2,
                     prediction[:, 1], (actual == 1)), axis=1), prediction


def fit_shared(rates, goals):
    home, away = rates[:, :2].T
    gh, ga = goals.T
    maximum = min(int(gh.max()), int(ga.max()))
    k = np.arange(maximum + 1)
    rh, ra = gh[:, None] - k, ga[:, None] - k
    possible = (rh >= 0) & (ra >= 0)
    rh, ra = map(lambda x: np.maximum(0, x), (rh, ra))
    denom = gammaln(rh+1) + gammaln(ra+1) + gammaln(k+1)

    def objective(ratio):
        shared = np.minimum(home, away)[:, None] * ratio
        logp = xlogy(rh, home[:, None]-shared) + xlogy(ra, away[:, None]-shared) + xlogy(k, shared) - denom
        p = np.where(possible, np.exp(logp), 0).sum(axis=1)
        return float(np.sum(home + away - shared[:, 0] - np.log(p)))

    return minimize_scalar(objective, bounds=(0, .4), method='bounded').x


def fit_rho(rates, goals):
    coef, _, _ = low_score_coefficients(*rates[:, :2].T, *goals.T)
    return minimize_scalar(lambda rho: -np.log(1 + rho * coef).sum(), bounds=(-.095, .0095),
                           method='bounded').x


def collect(predictor):
    history = predictor.history
    leagues = {SOURCE_TO_MODEL_CODE.get(c, c) for c in CONFIGURED_LEAGUES}
    leagues.update(set(OPEN_MATCHDAY_EXTRA_ROUTES) - {'cn.1', 'fi.1', 'kz.1'})
    assert len(leagues) == 48
    rate_rows, scores, codes, days = defaultdict(list), [], [], []
    for code in sorted(leagues):
        samples = history.matches_by_league[code]
        block = -1
        for row in samples:
            if row.match_date < VALIDATION_START:
                continue
            original = predictor.predict(code, row.home_team, row.away_team, row.match_date)
            if original['status'] != 'PREVIEW_ONLY':
                continue
            block_start = training_block(row.match_date)
            if block_start != block:
                block = block_start
                models = {(option, dc): fit_strength(samples, block, option, dc)
                          for option in PARAMETERS for dc in (False, True)}
            home, away = map(normalize_team_name, (row.home_team, row.away_team))
            rate = (*original['expected_goals'].values(), RHO)
            rate_rows['R41'].append(rate)
            rate_rows['R41_Poisson'].append((*rate[:2], 0))
            for (option, dc), fit in models.items():
                key = f'{"DC" if dc else "Poisson"}_MLE_{option[0]}_{option[1]}'
                rate_rows[key].append(fit_prediction(fit, home, away, rate))
            codes.append(code)
            days.append(row.match_date.isoformat())
            scores.append((row.home_goals, row.away_goals))
        print(f'{code}: {len(scores)} matches so far', flush=True)
    return {key: np.asarray(val) for key, val in rate_rows.items()}, np.asarray(scores), np.asarray(codes), np.asarray(days)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--history-cache', type=Path, required=True)
    args = parser.parse_args()
    assemble_history()
    model = load_default_predictor()
    updates = refresh_history(model.history, args.history_cache, datetime.now(timezone.utc))
    rates, goals, codes, days = collect(model)
    val = days < HOLDOUT_START.isoformat()
    rho = fit_rho(rates['R41'][val], goals[val])
    shared = fit_shared(rates['R41'][val], goals[val])
    rates['R41_rho_fit'] = rates['R41'].copy()
    rates['R41_rho_fit'][:, 2] = rho
    rates['R41_bivariate'] = rates['R41']
    metrics = ('accuracy', 'log_loss_1x2', 'brier', 'log_loss_score', 'top3_score', 'goal_mae',
               'predicted_draw_rate', 'observed_draw_rate')
    validation, heldout = {}, {}
    computed, forecasts = {}, {}
    for name, rows in rates.items():
        batches = [measure(rows[i:i+384], goals[i:i+384], shared=shared if name == 'R41_bivariate' else 0)
                   for i in range(0, len(rows), 384)]
        computed[name] = np.concatenate([batch[0] for batch in batches])
        forecasts[name] = np.concatenate([batch[1] for batch in batches])
        for section, mask in ((validation, val), (heldout, ~val)):
            values = computed[name][mask]
            league_values = [computed[name][mask & (codes == code)].mean(axis=0)
                             for code in sorted(set(codes[mask]))]
            section[name] = {'matches': len(values), 'leagues': len(league_values),
                             'per_match': dict(zip(metrics, values.mean(axis=0))),
                             'equal_league': dict(zip(metrics, np.mean(league_values, axis=0)))}
    chosen = min(validation, key=lambda name: validation[name]['per_match']['log_loss_1x2'])
    # Paired bootstrap by week. Selection is performed on validation only.
    week = np.asarray([date.fromisoformat(d).toordinal() // 7 for d in days[~val]])
    delta = computed[chosen][~val] - computed['R41'][~val]
    unique, inverse = np.unique(week, return_inverse=True)
    n = np.bincount(inverse)
    parts = np.stack([np.bincount(inverse, weights=column) for column in delta.T], axis=1)
    draws = np.random.default_rng(41).integers(len(unique), size=(3000, len(unique)))
    boot = parts[draws].sum(axis=1) / n[draws].sum(axis=1)[:, None]
    ci = dict(zip(metrics, np.quantile(boot, [.025, .975], axis=0).T.tolist()))
    actual = np.where(goals[:, 0] > goals[:, 1], 0, np.where(goals[:, 0] == goals[:, 1], 1, 2))[~val]
    calibration, by_year = {}, {}
    for name in dict.fromkeys(('R41', chosen)):
        probabilities = forecasts[name][~val]
        calibration[name] = {}
        for label_no, outcome in enumerate(OUTCOMES):
            values = probabilities[:, label_no]
            buckets = np.minimum((values * 5).astype(int), 4)
            calibration[name][outcome] = [
                {'min_probability': k / 5, 'max_probability': (k + 1) / 5,
                 'n': int((buckets == k).sum()),
                 'predicted': float(values[buckets == k].mean()),
                 'observed': float((actual[buckets == k] == label_no).mean())}
                for k in range(5) if (buckets == k).any()
            ]
        by_year[name] = {}
        for year in sorted(set(d[:4] for d in days[~val])):
            subset = ~val & np.char.startswith(days, year)
            by_year[name][year] = {'matches': int(subset.sum()), 'leagues': len(set(codes[subset])),
                                   **dict(zip(metrics, computed[name][subset].mean(axis=0)))}
    report = {'validation_start': VALIDATION_START.isoformat(), 'holdout_start': HOLDOUT_START.isoformat(),
              'holdout_end': max(days), 'selected_by_validation_1x2_log_loss': chosen,
              'validation': validation, 'holdout': heldout, 'delta_95pct_by_week': ci,
              'holdout_calibration': calibration, 'holdout_by_year': by_year,
              'fitted_rho': rho, 'fitted_shared_fraction': shared, 'history_updates': updates,
              'history_archive_sha256': model.history.archive_hashes,
              'history_source_revisions': model.history.source_revisions}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(chosen, ci, flush=True)


if __name__ == '__main__':
    main()
