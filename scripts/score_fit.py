"""Weighted, regularized Poisson fit used by the BACAZO model comparison."""
from __future__ import annotations

from datetime import date
from functools import lru_cache

import numpy as np
from scipy.optimize import minimize

from bacazo_scoreline.engine import RHO, score_matrix
from bacazo_scoreline.history import normalize_team_name
from model_comparison import OUTCOMES, TRIAL_ID


LOG_THETA_BOUNDS = np.log([0.08, 10])
TRAINING_BLOCK_DAYS = 14
TRIAL_SETTINGS = (270, 10)


def training_block(day):
    ordinal = day.toordinal()
    return ordinal - ordinal % TRAINING_BLOCK_DAYS


def low_score_coefficients(home, away, hg, ag):
    both_zero = (hg == 0) & (ag == 0)
    home_zero = (hg == 0) & (ag == 1)
    away_zero = (hg == 1) & (ag == 0)
    both_one = (hg == 1) & (ag == 1)
    return (-home * away * both_zero + home * home_zero + away * away_zero - both_one,
            -home * away * both_zero + home * home_zero,
            -home * away * both_zero + away * away_zero)


def fit_strength(history, cutoff, options, dc):
    half_life, ridge = options
    teams = {}
    home, away, hg, ag, age = [], [], [], [], []
    for row in history:
        gap = cutoff - row.match_date.toordinal()
        if gap <= 0:
            break
        h, a = (normalize_team_name(n) for n in (row.home_team, row.away_team))
        home.append(teams.setdefault(h, len(teams)))
        away.append(teams.setdefault(a, len(teams)))
        hg.append(row.home_goals)
        ag.append(row.away_goals)
        age.append(gap)
    if len(hg) < 30:
        return None
    home, away, hg, ag = map(np.asarray, (home, away, hg, ag))
    weights = np.exp2(-np.asarray(age) / half_life)
    n = len(teams)

    def objective(params):
        attack, defence = params[2:2+n], params[2+n:2+2*n]
        eta_h = params[0] + attack[home] - defence[away]
        eta_a = params[1] + attack[away] - defence[home]
        log_h = np.clip(eta_h, *LOG_THETA_BOUNDS)
        log_a = np.clip(eta_a, *LOG_THETA_BOUNDS)
        lam_h, lam_a = np.exp(log_h), np.exp(log_a)
        loss = lam_h + lam_a - hg * log_h - ag * log_a
        error_h, error_a = lam_h - hg, lam_a - ag
        bias = attack @ attack + defence @ defence
        drho = []
        if dc:
            rho = params[-1]
            coeff, grad_h, grad_a = low_score_coefficients(lam_h, lam_a, hg, ag)
            tau = 1 + rho * coeff
            loss -= np.log(tau)
            error_h -= rho * grad_h / tau
            error_a -= rho * grad_a / tau
            bias += 100 / ridge * (rho - RHO) ** 2
            drho = [-(weights @ (coeff / tau)) + 100 * (rho - RHO)]
        err_h = weights * error_h * (log_h == eta_h)
        err_a = weights * error_a * (log_a == eta_a)
        grad_attack = np.bincount(home, err_h, minlength=n) + np.bincount(away, err_a, minlength=n)
        grad_defence = -np.bincount(away, err_h, minlength=n) - np.bincount(home, err_a, minlength=n)
        gradient = np.r_[sum(err_h), sum(err_a), grad_attack + ridge * attack,
                         grad_defence + ridge * defence, drho]
        return weights @ loss + ridge * 0.5 * bias, gradient

    initial = np.r_[np.log(np.maximum([np.average(hg, weights=weights), np.average(ag, weights=weights)], 0.1)),
                    np.zeros(2 * n), [RHO] if dc else []]
    bounds = [(None, None)] * (2 + 2 * n) + ([(-0.095, 0.0095)] if dc else [])
    result = minimize(objective, initial, method='L-BFGS-B', jac=True, bounds=bounds,
                      options={'maxiter': 150, 'ftol': 1e-10})
    if not result.success:
        return None
    p = result.x
    return (p[0], p[1], dict(zip(teams, p[2:2+n])), dict(zip(teams, p[2+n:2+2*n])),
            p[-1] if dc else 0)


def fit_prediction(model, home, away, baseline):
    if model is None:
        return baseline
    lh, la, attack, defence, rho = model
    if home not in attack or away not in attack:
        return baseline
    return (*np.exp(np.clip([lh + attack[home] - defence[away], la + attack[away] - defence[home]],
                           *LOG_THETA_BOUNDS)), rho)



def trial_predictor(history):
    """Compare the fitted model using the original prediction's exclusive data cutoff."""
    @lru_cache(maxsize=48)
    def fit(code, block):
        return fit_strength(history.matches_by_league[code], block, TRIAL_SETTINGS, dc=True)

    def predict(fixture, baseline):
        # The display overlay includes old, frozen forecasts without live model fixture metadata.
        target = baseline.get('fixture')
        quality = baseline.get('data_quality') or {}
        if target is None or 'exclusive_cutoff_date' not in quality:
            return None
        cutoff = date.fromisoformat(quality['exclusive_cutoff_date'])
        block = training_block(cutoff)
        code = target['league_code']
        names = quality.get('model_team_names') or fixture
        normalized = [normalize_team_name(names[k]) for k in ('home', 'away')]
        fitted = fit(code, block)
        rates = fit_prediction(fitted, *normalized, baseline=None)
        fallback = rates is None
        if fallback:
            home, away = (baseline['expected_goals'][k] for k in ('home', 'away'))
            rho = baseline['model']['rho']
            totals = baseline['probabilities_1x2']
            top = [[item['home_goals'], item['away_goals']] for item in baseline['top_scores']]
        else:
            home, away, rho = map(float, rates)
            matrix, _ = score_matrix(home, away, rho)
            totals = dict.fromkeys(OUTCOMES, 0.0)
            for chance, hg, ag in matrix:
                totals[OUTCOMES[0 if hg > ag else 2 if hg < ag else 1]] += chance
            ranked = sorted(matrix, key=lambda item: (-item[0], item[1], item[2]))[:3]
            top = [[hg, ag] for _, hg, ag in ranked]
        return {
            'model_id': TRIAL_ID,
            'exclusive_training_date': date.fromordinal(block).isoformat(),
            'probabilities_1x2': totals,
            'top3': top,
            'r41_fallback': fallback,
            'expected_goals': {'home': home, 'away': away},
            'rho': rho,
            'history_source_revisions': dict(history.source_revisions),
        }

    def safe_predict(fixture, baseline):
        try:
            return predict(fixture, baseline)
        except (ArithmeticError, KeyError, TypeError, ValueError) as exc:
            print(f"Paired forecast unavailable for {fixture.get('candidate_key')}: {exc}", flush=True)
            return None

    return safe_predict
