"""Split the published score distribution by margin of victory."""
from itertools import accumulate
import math


def one_goal_win(prediction):
    """Return the two one-goal probabilities for a recognized R41 forecast."""
    from bacazo_scoreline.engine import RHO, _poisson_distribution

    model = prediction.get("model") or {}
    distribution = model.get("distribution")
    if distribution == "POISSON_DIXON_COLES" and model.get("rho") == RHO:
        rho = RHO
    elif distribution == "INDEPENDENT_POISSON":
        rho = 0.0
    else:
        return None

    expected = prediction.get("expected_goals") or {}
    home, away = expected.get("home"), expected.get("away")
    if not all(type(value) in (float, int) and 0 < value <= 10 for value in (home, away)):
        return None
    published = prediction.get("probabilities_1x2") or {}
    if not all(type(published.get(key)) in (float, int) for key in ("home_win", "draw", "away_win")):
        return None

    home_dist = _poisson_distribution(home, 5e-12)
    away_dist = _poisson_distribution(away, 5e-12)
    delta = -rho * home * away * home_dist[0] * away_dist[0]
    mass = sum(home_dist) * sum(away_dist)
    away_cdf = list(accumulate(away_dist))
    home_win = (sum(prob * away_cdf[min(goals - 1, len(away_cdf) - 1)]
                    for goals, prob in enumerate(home_dist) if goals) - delta) / mass
    draw = (sum(a * b for a, b in zip(home_dist, away_dist)) + 2 * delta) / mass
    actual = {"home_win": home_win, "draw": draw, "away_win": 1 - home_win - draw}
    if any(not math.isclose(value, published[key], rel_tol=0, abs_tol=1e-7)
           for key, value in actual.items()):
        return None

    # Dixon–Coles removes the same delta from 1–0 and 0–1.
    home_one = (sum(a * b for a, b in zip(home_dist[1:], away_dist)) - delta) / mass
    away_one = (sum(a * b for a, b in zip(home_dist, away_dist[1:])) - delta) / mass
    if not (0 <= home_one <= published["home_win"] and 0 <= away_one <= published["away_win"]):
        return None
    return {"home": home_one, "away": away_one}
