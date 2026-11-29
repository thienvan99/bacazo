"""Describe a published forecast using the same score distribution as the engine."""

from math import isclose, isfinite


def score_analysis(prediction):
    from bacazo_scoreline.engine import score_matrix

    model = prediction.get('model') or {}
    distribution = model.get('distribution')
    if distribution == 'POISSON_DIXON_COLES':
        rho = model.get('rho')
    elif distribution == 'INDEPENDENT_POISSON':
        rho = 0.0
    else:
        return None
    if type(rho) not in (int, float) or not isfinite(rho):
        return None

    expected = prediction.get('expected_goals') or {}
    home, away = expected.get('home'), expected.get('away')
    if not all(type(value) in (int, float) and 0 < value <= 10 for value in (home, away)):
        return None

    published = prediction.get('probabilities_1x2') or {}
    try:
        matrix, mass = score_matrix(home, away, rho)
    except (ValueError, ArithmeticError):
        return None
    outcomes = {'home_win': 0.0, 'draw': 0.0, 'away_win': 0.0}
    home_one = away_one = 0.0
    for p, hg, ag in matrix:
        outcomes['home_win' if hg > ag else 'away_win' if hg < ag else 'draw'] += p
        if hg - ag == 1:
            home_one += p
        elif ag - hg == 1:
            away_one += p

    top = prediction.get('top_scores') or []
    actual = sorted(matrix, key=lambda cell: (-cell[0], cell[1], cell[2]))[:3]
    if (len(top) != len(actual)
            or any((hg, ag) != (item.get('home_goals'), item.get('away_goals'))
                   or type(item.get('probability')) not in (int, float)
                   or not isclose(p, item['probability'], rel_tol=0, abs_tol=1e-7)
                   for (p, hg, ag), item in zip(actual, top))
            or any(type(published.get(k)) not in (int, float)
                   or not isclose(value, published[k], rel_tol=0, abs_tol=1e-7)
                   for k, value in outcomes.items())):
        return None
    return mass, {'home': home_one, 'away': away_one}
