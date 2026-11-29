from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable
import math

from .history import HistoryStore, normalize_team_name, parse_iso_date


MODEL_ID = "BACAZO_SCORELINE_74"
MODEL_VERSION = "2.0.0-rc1"
RHO = -0.05


def _poisson_distribution(lam: float, tail_tolerance: float, max_goals: int = 200) -> list[float]:
    if not math.isfinite(lam) or lam < 0 or lam > 40:
        raise ValueError(f"lambda ngoài miền hỗ trợ: {lam}")
    p = math.exp(-lam)
    probs = [p]
    cumulative = p
    goals = 0
    while goals < 1 or (1.0 - cumulative) > tail_tolerance:
        goals += 1
        if goals > max_goals:
            raise ArithmeticError("Không hội tụ được phân phối Poisson trong giới hạn.")
        p = probs[-1] * lam / goals
        probs.append(p)
        cumulative += p
    return probs


def score_matrix(home: float, away: float, rho: float, tail_tolerance: float = 5e-12):
    """Return (probability, home goals, away goals) cells and mass before normalization."""
    home_probs = _poisson_distribution(home, tail_tolerance)
    away_probs = _poisson_distribution(away, tail_tolerance)
    delta = -rho * home * away * home_probs[0] * away_probs[0]
    matrix = []
    for hg, hp in enumerate(home_probs):
        for ag, ap in enumerate(away_probs):
            probability = hp * ap
            if hg < 2 and ag < 2:
                probability += delta if hg == ag else -delta
            if not math.isfinite(probability) or probability < 0:
                raise ValueError("Invalid score probability")
            matrix.append((probability, hg, ag))

    mass = sum(item[0] for item in matrix)
    if abs(1 - mass) > 2 * tail_tolerance + 1e-14:
        raise ValueError("Invalid score matrix mass")
    return [(p / mass, hg, ag) for p, hg, ag in matrix], mass

class ScorelinePredictor:
    """
    Weighted scoring rates and a Dixon–Coles scoreline distribution.

    Formula:
      w = 2 ** (-days_old / half_life_days)
      GF = (sum(w * goals_for) + k * league_mean) / (sum(w) + k)
      GA = (sum(w * goals_against) + k * league_mean) / (sum(w) + k)
      ATT = GF / league_mean
      DEF = GA / league_mean
      lambda_home = league_home_mean * ATT_home * DEF_away
      lambda_away = league_away_mean * ATT_away * DEF_home
      Shift -rho * lambda_home * lambda_away * P(0,0) to each of 0-0 and 1-1
      from 1-0 and 0-1 respectively. One joint distribution supplies 1X2 and top scores.
    """

    def __init__(
        self,
        history: HistoryStore,
        *,
        half_life_days: int = 540,
        smoothing_matches: float = 10.0,
        min_league_matches: int = 30,
        stale_warning_days: int = 180,
        poisson_tail_tolerance: float = 5e-12,
    ) -> None:
        if half_life_days <= 0:
            raise ValueError("half_life_days phải lớn hơn 0")
        if smoothing_matches < 0:
            raise ValueError("smoothing_matches không được âm")
        self.history = history
        self.half_life_days = half_life_days
        self.smoothing_matches = float(smoothing_matches)
        self.min_league_matches = min_league_matches
        self.stale_warning_days = stale_warning_days
        self.poisson_tail_tolerance = poisson_tail_tolerance
        self._cached_statistics = lru_cache(maxsize=96)(self._history_statistics)

    @classmethod
    def from_archives(
        cls,
        archive_paths: Iterable[str | Path],
        *,
        verify_sha256: bool = True,
        expected_leagues: int = 20,
        **kwargs: Any,
    ) -> "ScorelinePredictor":
        history = HistoryStore.from_archives(
            archive_paths,
            verify_sha256=verify_sha256,
            expected_leagues=expected_leagues,
        )
        return cls(history, **kwargs)

    def _history_statistics(self, code, target_date, _revision):
        # Keep a separate cached snapshot for each revision of the in-memory history.
        matches = self.history.matches_by_league.get(code, ())
        count = bisect_left(matches, target_date, key=lambda match: match.match_date)
        if count < max(1, self.min_league_matches):
            return count, None, None, None
        league = [0., 0., 0.]
        teams = defaultdict(lambda: [0., 0., 0., 0])
        for match in matches[:count]:
            weight = 2.0 ** (-(target_date - match.match_date).days / self.half_life_days)
            hg, ag = match.home_goals, match.away_goals
            league[0] += weight
            league[1] += weight * hg
            league[2] += weight * ag
            for team, gf, ga in ((match.home_team, hg, ag), (match.away_team, ag, hg)):
                row = teams[normalize_team_name(team)]
                row[0] += weight
                row[1] += weight * gf
                row[2] += weight * ga
                row[3] += 1
        return count, matches[count-1].match_date, league, dict(teams)

    def _team_strength(self, stats, league_mean):
        weight_sum, weighted_gf, weighted_ga, raw_matches = stats
        k = self.smoothing_matches
        denominator = weight_sum + k
        if denominator <= 0 or league_mean <= 0:
            raise ValueError("Không đủ dữ liệu để tính sức mạnh đội.")
        gf_mean = (weighted_gf + k * league_mean) / denominator
        ga_mean = (weighted_ga + k * league_mean) / denominator
        return {
            "weighted_matches": weight_sum,
            "raw_matches": float(raw_matches),
            "goals_for_mean": gf_mean,
            "goals_against_mean": ga_mean,
            "attack_strength": gf_mean / league_mean,
            "defence_vulnerability": ga_mean / league_mean,
        }

    def predict(
        self,
        league_code: str,
        home_team: str,
        away_team: str,
        fixture_date: str | date,
        *,
        top_n: int = 3,
        as_of_date: str | date | None = None,
    ) -> dict[str, Any]:
        if top_n < 1 or top_n > 10:
            raise ValueError("top_n phải nằm trong khoảng 1..10")
        target_date = parse_iso_date(fixture_date)
        cutoff = target_date if as_of_date is None else min(target_date, parse_iso_date(as_of_date))
        code = str(league_code).strip()

        if code not in self.history.league_names:
            return self._no_prediction(
                code, home_team, away_team, target_date,
                "UNSUPPORTED_LEAGUE", "Mã giải không có trong lịch sử đã kiểm tra."
            )

        if self.history.competition_kinds.get(code) == 'national_tournament':
            return self._no_prediction(
                code, home_team, away_team, target_date, "UNVERIFIED_REGULATION_SCORE_OR_VENUE",
                "Dữ liệu chưa xác định tỷ số 90 phút hoặc vai trò sân nhà."
            )

        try:
            home_key = normalize_team_name(home_team)
            away_key = normalize_team_name(away_team)
        except ValueError as exc:
            return self._no_prediction(code, home_team, away_team, target_date, "INVALID_TEAM", str(exc))

        if home_key == away_key:
            return self._no_prediction(
                code, home_team, away_team, target_date,
                "INVALID_FIXTURE", "Tên đội chủ nhà và đội khách bị trùng."
            )

        count, latest_date, league, teams = self._cached_statistics(code, cutoff, self.history.revision)
        if league is None:
            return self._no_prediction(
                code, home_team, away_team, target_date,
                "INSUFFICIENT_LEAGUE_HISTORY",
                f"Chỉ có {count} trận trước ngày dự báo; cần ít nhất {max(1, self.min_league_matches)}.",
            )
        weight_sum, weighted_home_goals, weighted_away_goals = league
        if weight_sum <= 0:
            return self._no_prediction(
                code, home_team, away_team, target_date,
                "NO_WEIGHTED_HISTORY", "Không có trọng số lịch sử hợp lệ."
            )

        league_home_mean = weighted_home_goals / weight_sum
        league_away_mean = weighted_away_goals / weight_sum
        league_mean = (league_home_mean + league_away_mean) / 2.0

        if not all(math.isfinite(x) and x > 0 for x in (league_home_mean, league_away_mean, league_mean)):
            return self._no_prediction(
                code, home_team, away_team, target_date,
                "INVALID_LEAGUE_BASELINE", "Mặt bằng bàn thắng của giải không hợp lệ."
            )

        neutral = (0., 0., 0., 0)
        home_strength = self._team_strength(teams.get(home_key, neutral), league_mean)
        away_strength = self._team_strength(teams.get(away_key, neutral), league_mean)

        warnings: list[dict[str, str]] = []
        if home_strength["raw_matches"] == 0:
            warnings.append({
                "code": "HOME_TEAM_NO_HISTORY",
                "message": "Đội chủ nhà chưa có lịch sử trong giải; dùng sức mạnh trung tính của giải."
            })
        elif home_strength["weighted_matches"] < 5:
            warnings.append({
                "code": "HOME_TEAM_LOW_HISTORY",
                "message": "Lịch sử có trọng số của đội chủ nhà còn ít."
            })

        if away_strength["raw_matches"] == 0:
            warnings.append({
                "code": "AWAY_TEAM_NO_HISTORY",
                "message": "Đội khách chưa có lịch sử trong giải; dùng sức mạnh trung tính của giải."
            })
        elif away_strength["weighted_matches"] < 5:
            warnings.append({
                "code": "AWAY_TEAM_LOW_HISTORY",
                "message": "Lịch sử có trọng số của đội khách còn ít."
            })

        history_age_days = (target_date - latest_date).days
        if history_age_days > self.stale_warning_days:
            warnings.append({
                "code": "STALE_LEAGUE_HISTORY",
                "message": (
                    f"Kết quả mới nhất của giải cách ngày dự báo {history_age_days} ngày; "
                    "cần cập nhật lịch sử trước khi coi đây là dự báo hiện hành."
                )
            })

        lambda_home = league_home_mean * home_strength["attack_strength"] * away_strength["defence_vulnerability"]
        lambda_away = league_away_mean * away_strength["attack_strength"] * home_strength["defence_vulnerability"]

        if not all(math.isfinite(x) and 0 < x for x in (lambda_home, lambda_away)):
            return self._no_prediction(
                code, home_team, away_team, target_date,
                "INVALID_EXPECTED_GOALS", "Lambda không nằm trong miền số học được hỗ trợ."
            )

        lambda_home = min(10., max(.08, lambda_home))
        lambda_away = min(10., max(.08, lambda_away))
        try:
            matrix, matrix_mass = score_matrix(lambda_home, lambda_away, RHO, self.poisson_tail_tolerance)
        except (ValueError, ArithmeticError):
            return self._no_prediction(
                code, home_team, away_team, target_date,
                "INVALID_SCORE_MATRIX", "Không tạo được ma trận xác suất tỷ số."
            )
        matrix.sort(key=lambda item: (-item[0], item[1], item[2]))
        selected = matrix[:top_n]

        p_home = sum(prob for prob, hg, ag in matrix if hg > ag)
        p_draw = sum(prob for prob, hg, ag in matrix if hg == ag)
        p_away = sum(prob for prob, hg, ag in matrix if hg < ag)

        return {
            "fixture": {
                "league_code": code,
                "league_name": self.history.league_names[code],
                "home_team": home_team,
                "away_team": away_team,
                "fixture_date": target_date.isoformat(),
            },
            "model": {
                "model_id": MODEL_ID,
                "model_version": MODEL_VERSION,
                "half_life_days": self.half_life_days,
                "smoothing_matches": self.smoothing_matches,
                "distribution": "POISSON_DIXON_COLES",
                "rho": RHO,
            },
            "status": "PREVIEW_ONLY",
            "data_quality": {
                "status": "WARNING" if warnings else "OK",
                "warnings": warnings,
                "league_history_matches_before_fixture": count,
                "exclusive_cutoff_date": cutoff.isoformat(),
                "latest_history_date": latest_date.isoformat(),
                "history_age_days": history_age_days,
                "history_sha256": dict(self.history.archive_hashes),
            },
            "league_baseline": {
                "home_goals_mean": league_home_mean,
                "away_goals_mean": league_away_mean,
                "team_goals_mean": league_mean,
            },
            "team_strength": {
                "home": home_strength,
                "away": away_strength,
            },
            "expected_goals": {
                "home": lambda_home,
                "away": lambda_away,
            },
            "probabilities_1x2": {
                "home_win": p_home,
                "draw": p_draw,
                "away_win": p_away,
            },
            "top_scores": [
                {
                    "score": f"{hg}-{ag}",
                    "home_goals": hg,
                    "away_goals": ag,
                    "probability": prob,
                }
                for prob, hg, ag in selected
            ],
            "probability_mass_before_normalization": matrix_mass,
        }

    @staticmethod
    def _no_prediction(
        league_code: str,
        home_team: str,
        away_team: str,
        fixture_date: date,
        code: str,
        message: str,
    ) -> dict[str, Any]:
        return {
            "fixture": {
                "league_code": league_code,
                "home_team": home_team,
                "away_team": away_team,
                "fixture_date": fixture_date.isoformat(),
            },
            "model": {
                "model_id": MODEL_ID,
                "model_version": MODEL_VERSION,
            },
            "status": "NO_PREDICTION",
            "data_quality": {
                "status": "ERROR",
                "warnings": [{"code": code, "message": message}],
            },
            "top_scores": [],
            "probabilities_1x2": None,
            "expected_goals": None,
        }

    def predict_many(self, fixtures: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        results = []
        for fixture in fixtures:
            results.append(self.predict(
                league_code=fixture["league_code"],
                home_team=fixture["home_team"],
                away_team=fixture["away_team"],
                fixture_date=fixture["fixture_date"],
                top_n=fixture.get("top_n", 3),
                as_of_date=fixture.get("as_of_date"),
            ))
        return results

    def add_completed_matches(self, rows: Iterable[dict[str, Any]]) -> dict[str, int]:
        """Add completed results to the in-memory history index; no disk/DB write occurs."""
        return self.history.add_completed_matches(rows)


def load_default_predictor(
    *,
    verify_sha256: bool = True,
    **kwargs: Any,
) -> ScorelinePredictor:
    """Load the 74-competition history and the one R41 league it does not contain."""
    data_dir = Path(__file__).resolve().parent.parent / "data"
    return ScorelinePredictor(HistoryStore.from_openfootball74(data_dir, verify_sha256=verify_sha256), **kwargs)
