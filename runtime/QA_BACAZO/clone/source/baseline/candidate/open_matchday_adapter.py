"""OpenMatchday 2026/27 fixtures + results adapter.

Pure parsing only; no network, filesystem, database, model or admission calls.
The provider's result score is retained as an unverified source full-time score:
this adapter does NOT certify it as a regulation-time (90-minute) result.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from io import StringIO
from typing import Any
import csv
import hashlib
import json
import re
import unicodedata

MAX_BYTES = 4 * 1024 * 1024
MAX_FIXTURES = 1200
MAX_RESULTS = 1200
MAX_BUILD_AGE_HOURS = 48
SEASON = "2026-27"
SEASON_CODE = "2627"
PROVIDER = "open-matchday"
LICENSE_CLASS = "NON_COMMERCIAL_ONLY"
LICENSE_REFERENCE = "https://github.com/oladeeayo/open-matchday"

# Only the 2026/27 league files verified in the published league index.
# at.2 (Austrian 2. Liga) is deliberately not listed: no matching current-season
# fixture dataset was found in this source.
OPEN_MATCHDAY_ROUTES = {
    "de.2": "GER_2_2-bundesliga",
    "it.2": "ITA_2_serie-b",
    "en.3": "ENG_3_league-one",
    "en.4": "ENG_4_league-two",
    "es.2": "ESP_2_segunda-division",
    "fr.2": "FRA_2_ligue-2",
    "at.1": "AUT_1_bundesliga",
    "be.1": "BEL_1_pro-league",
    "ch.1": "SUI_1_super-league",
    "sco.1": "SCO_1_premiership",
    "tr.1": "TUR_1_super-lig",
    "nl.1": "NED_1_eredivisie",
    "pt.1": "POR_1_primeira-liga",
}
# Optional current-season fixture feeds. These may have zero fixtures in the off-season.
OPEN_MATCHDAY_EXTRA_ROUTES = {
    'gr.1': 'GRE_1_super-league', 'dk.1': 'DEN_1_superliga', 'se.1': 'SWE_1_allsvenskan',
    'no.1': 'NOR_1_eliteserien', 'ro.1': 'ROU_1_liga-1', 'ru.1': 'RUS_1_premier-liga',
    'pl.1': 'POL_1_ekstraklasa', 'pl.2': 'POL_2_division-1', 'wal.1': 'WAL_1_cymru-premier',
    'hr.1': 'CRO_1_hnl', 'cz.1': 'CZE_1_chance-liga', 'ua.1': 'UKR_1_premier-league',
    'cy.1': 'CYP_1_first-division', 'sk.1': 'SVK_1_nike-liga', 'si.1': 'SVN_1_prva-liga',
    'fi.1': 'FIN_1_veikkausliiga', 'nl.2': 'NED_2_eerste-divisie',
}
OPENFOOTBALL_EXPANSION_ROUTES = {
    'en.5': 'ENG_5_national-league', 'de.3': 'GER_3_3-liga', 'br.1': 'BRA_1_serie-a',
    'br.2': 'BRA_2_serie-b', 'ar.1': 'ARG_1_liga-profesional', 'mx.1': 'MEX_1_liga-mx',
    'mx.2': 'MEX_2_liga-expansion', 'mls': 'USA_1_mls', 'jp.1': 'JPN_1_j1-league',
    'au.1': 'AUS_1_a-league', 'cn.1': 'CHN_1_super-league', 'kz.1': 'KAZ_1_premier-league',
}
UEFA_LEAGUE_PHASE = {
    'uefa.cl': ('UEFA_1_champions-league', '2026-09-08', '2027-01-27', 8),
    'uefa.el': ('UEFA_1_europa-league', '2026-09-16', '2027-01-28', 8),
    'uefa.conf': ('UEFA_1_conference-league', '2026-10-15', '2026-12-17', 6),
}
OPENFOOTBALL_EXPANSION_ROUTES.update({code:phase[0] for code,phase in UEFA_LEAGUE_PHASE.items()})
OPEN_MATCHDAY_EXTRA_ROUTES.update(OPENFOOTBALL_EXPANSION_ROUTES)
OPEN_MATCHDAY_FIXTURE_ROUTES = {**OPEN_MATCHDAY_ROUTES, **OPEN_MATCHDAY_EXTRA_ROUTES}

OPEN_MATCHDAY_NAMES = {
    "de.2": "2. Bundesliga",
    "it.2": "Serie B",
    "en.3": "EFL League One",
    "en.4": "EFL League Two",
    "es.2": "Segunda División",
    "fr.2": "Ligue 2",
    "at.1": "Austrian Bundesliga",
    "be.1": "Belgian Pro League",
    "ch.1": "Swiss Super League",
    "sco.1": "Scottish Premiership",
    "tr.1": "Süper Lig",
    "nl.1": "Eredivisie",
    "pt.1": "Primeira Liga",
}
EXPECTED_FIXTURE_HEADERS = ("gw", "date", "time", "home", "away")
EXPECTED_RESULT_HEADERS = (
    "gw", "date", "time", "home", "away", "ft_home", "ft_away", "ft_result",
    "ht_home", "ht_away", "ht_result", "home_shots", "away_shots",
    "home_target", "away_target", "home_fouls", "away_fouls", "home_corners",
    "away_corners", "home_corners_1h", "away_corners_1h", "home_corners_2h",
    "away_corners_2h", "home_yellow", "away_yellow", "home_red", "away_red",
    "goal_minutes", "source",
)
RESULT_SOURCES = frozenset(("openligadb", "fixturedl", "espn", "fd.co.uk", "soccerway"))
OPTIONAL_RESULT_INTEGER_FIELDS = (
    "ht_home", "ht_away", "home_shots", "away_shots", "home_target", "away_target",
    "home_fouls", "away_fouls", "home_corners", "away_corners", "home_corners_1h",
    "away_corners_1h", "home_corners_2h", "away_corners_2h", "home_yellow",
    "away_yellow", "home_red", "away_red",
)
CORNER_FIELDS = (
    "home_corners", "away_corners", "home_corners_1h", "away_corners_1h",
    "home_corners_2h", "away_corners_2h",
)


class InvalidOpenMatchday(ValueError):
    pass


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise InvalidOpenMatchday(message)


def _unique_object(pairs):
    out = {}
    for key, value in pairs:
        _require(key not in out, "duplicate JSON member")
        out[key] = value
    return out


def _team(value: Any) -> str:
    _require(isinstance(value, str) and 0 < len(value.strip()) <= 180, "invalid team")
    _require(not any(unicodedata.category(c).startswith("C") for c in value), "control character in team")
    value = unicodedata.normalize("NFC", " ".join(value.strip().split()))
    _require(bool(value), "empty team")
    return value


def _candidate_key(season: str, league: str, home: str, away: str) -> str:
    # Keep the same stable key used by the existing fixture adapter. Date is
    # intentionally excluded so a rescheduled match keeps the same candidate ID.
    return json.dumps([season, league, home.casefold(), away.casefold()], ensure_ascii=False, separators=(",", ":"))


def _parse_source_date(raw_date: Any, *, season: str) -> date:
    _require(isinstance(raw_date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date) is not None, "invalid fixture date")
    try:
        parsed = date.fromisoformat(raw_date)
    except ValueError as exc:
        raise InvalidOpenMatchday("invalid calendar date") from exc
    _require(parsed.year in (2026, 2027), "fixture date outside 2026/27 season")
    return parsed


def _parse_gw(value: Any) -> int | None:
    _require(value == "" or (isinstance(value, str) and value.isascii() and value.isdigit() and 0 < int(value) <= 100), "invalid gameweek")
    return int(value) if value else None


def _parse_raw_time(value: Any, *, field: str) -> str | None:
    _require(value == "" or (isinstance(value, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value) is not None), f"invalid {field}")
    return value or None


def _parse_optional_int(value: Any, *, field: str) -> int | None:
    _require(value == "" or (isinstance(value, str) and value.isascii() and value.isdigit()), f"invalid {field}")
    if value == "":
        return None
    parsed = int(value)
    _require(0 <= parsed <= 100, f"out-of-range {field}")
    return parsed


def _result_code(home: int, away: int) -> str:
    return "H" if home > away else "A" if home < away else "D"


def _validate_csv_bytes(raw: bytes, *, label: str) -> str:
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, f"invalid {label} byte length")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise InvalidOpenMatchday(f"{label} must be UTF-8") from exc


def _read_csv_rows(text: str, *, expected_headers: tuple[str, ...], label: str):
    try:
        reader = csv.DictReader(StringIO(text, newline=""))
        _require(tuple(reader.fieldnames or ()) == expected_headers, f"unexpected {label} CSV headers")
        rows = list(reader)
    except (csv.Error, UnicodeError) as exc:
        raise InvalidOpenMatchday(f"invalid {label} CSV") from exc
    for row in rows:
        _require(isinstance(row, dict) and None not in row, f"malformed {label} CSV row")
        _require(set(row.keys()) == set(expected_headers), f"unexpected {label} CSV columns")
    return rows


def _require_route(season: str, league: str, revision: str, source_path: str, filename: str) -> None:
    routes = OPEN_MATCHDAY_FIXTURE_ROUTES if filename == "fixtures" else OPEN_MATCHDAY_ROUTES
    _require(season == SEASON, "unsupported season")
    _require(league in routes, "unsupported OpenMatchday league")
    _require(isinstance(revision, str) and re.fullmatch(r"[a-f0-9]{40}", revision) is not None, "invalid revision")
    expected_path = f"data/{routes[league]}/{filename}_{SEASON_CODE}.csv"
    _require(source_path == expected_path, "source path mismatch")


def parse_build_summary(
    raw: bytes,
    *,
    now: datetime | None = None,
    max_age_hours: int = MAX_BUILD_AGE_HOURS,
) -> dict[str, Any]:
    """Validate pinned 2026/27 build metadata before league CSVs are admitted."""
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "invalid summary byte length")
    _require(type(max_age_hours) is int and 1 <= max_age_hours <= 168, "invalid max age")
    try:
        doc = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=_unique_object,
            parse_constant=lambda value: (_ for _ in ()).throw(InvalidOpenMatchday("invalid JSON constant")),
        )
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise InvalidOpenMatchday("invalid build summary JSON") from exc
    _require(isinstance(doc, dict), "summary must be object")
    _require(doc.get("season") == SEASON_CODE, "wrong summary season")
    generated = doc.get("generated_utc")
    _require(isinstance(generated, str) and generated.endswith("Z"), "generated_utc must be UTC Z")
    try:
        generated_dt = datetime.fromisoformat(generated[:-1] + "+00:00")
    except ValueError as exc:
        raise InvalidOpenMatchday("invalid generated_utc") from exc
    _require(generated_dt.tzinfo is not None, "generated_utc timezone missing")
    generated = generated_dt.astimezone(timezone.utc)
    now = now or datetime.now(timezone.utc)
    _require(isinstance(now, datetime) and now.tzinfo is not None, "now must be timezone-aware")
    age_hours = (now.astimezone(timezone.utc) - generated).total_seconds() / 3600.0
    _require(age_hours >= -0.0834, "summary timestamp is in the future")
    _require(age_hours <= max_age_hours, "OPEN_MATCHDAY_BUILD_STALE")
    rows = doc.get("leagues")
    _require(isinstance(rows, list), "summary leagues missing")
    by_folder = {}
    for row in rows:
        _require(isinstance(row, dict), "invalid summary league row")
        folder = row.get("folder")
        _require(isinstance(folder, str) and folder not in by_folder, "duplicate/invalid summary folder")
        by_folder[folder] = row

    fixture_counts = {}
    result_counts = {}
    for code, folder in OPEN_MATCHDAY_ROUTES.items():
        row = by_folder.get("data/" + folder)
        _require(isinstance(row, dict), "missing summary league: " + code)
        _require(row.get("errors") == [], "source build has league errors: " + code)
        fixture_count = row.get("fixtures")
        _require(type(fixture_count) is int and 0 < fixture_count <= MAX_FIXTURES, "invalid fixture count: " + code)
        result_count = row.get("results")
        _require(type(result_count) is int and 0 <= result_count <= MAX_RESULTS, "invalid result count: " + code)
        fixture_counts[code] = fixture_count
        result_counts[code] = result_count

    extra = {}
    for code, folder in OPEN_MATCHDAY_EXTRA_ROUTES.items():
        row = by_folder.get('data/' + folder) or {}
        count = row.get('fixtures')
        if row.get('errors') == [] and type(count) is int and 0 <= count <= MAX_FIXTURES:
            extra[code] = count
    return {
        "provider": PROVIDER,
        "season": SEASON,
        "supplemental_fixture_counts": extra,
        "generated_utc": generated.isoformat().replace("+00:00", "Z"),
        "age_hours": round(age_hours, 3),
        "max_age_hours": max_age_hours,
        "fixtures_by_league": fixture_counts,
        "results_by_league": result_counts,
        "summary_sha256": hashlib.sha256(raw).hexdigest(),
        "license_class": LICENSE_CLASS,
        "license_reference": LICENSE_REFERENCE,
        "status": "FRESH_AND_VALID",
    }


def parse_fixture_csv(
    raw: bytes,
    *,
    season: str,
    league: str,
    revision: str,
    source_path: str,
    expected_count: int | None = None,
) -> dict[str, Any]:
    """Convert one upcoming-fixture CSV to the OwnerLive staging schema.

    The provider documents date as UTC and time as a fixed CET-1 convention.
    Time is preserved as raw text only; this adapter does not invent a timezone.
    """
    _require_route(season, league, revision, source_path, "fixtures")
    text = _validate_csv_bytes(raw, label="CSV")
    rows = _read_csv_rows(text, expected_headers=EXPECTED_FIXTURE_HEADERS, label="fixture")
    _require(0 < len(rows) <= MAX_FIXTURES, "invalid fixture count")
    if expected_count is not None:
        _require(type(expected_count) is int and len(rows) == expected_count, "SOURCE_FIXTURE_COUNT_MISMATCH")

    sha = hashlib.sha256(raw).hexdigest()
    fixtures = []
    seen = set()
    for index, row in enumerate(rows, start=2):
        raw_date = row.get("date")
        _parse_source_date(raw_date, season=season)
        home = _team(row.get("home"))
        away = _team(row.get("away"))
        _require(home.casefold() != away.casefold(), "same home and away team")
        raw_time = _parse_raw_time(row.get("time") or "", field="raw kickoff time")
        raw_gw = _parse_gw(row.get("gw") or "")
        if phase := UEFA_LEAGUE_PHASE.get(league):
            _, first, last, rounds = phase
            if not (first <= raw_date <= last and raw_gw is not None and 1 <= raw_gw <= rounds):
                continue

        folded = (season, league, home.casefold(), away.casefold())
        if league in OPEN_MATCHDAY_EXTRA_ROUTES:
            # Split-stage leagues can have a legitimate repeated home/away pairing.
            folded += (raw_date,)
        _require(folded not in seen, "duplicate fixture")
        seen.add(folded)
        key = _candidate_key(season, league, home, away)
        if league in OPEN_MATCHDAY_EXTRA_ROUTES:
            key = hashlib.sha256(f'{key}|{raw_date}'.encode('utf8')).hexdigest()
        fixtures.append({
            "candidate_key": key,
            "season": season,
            "league": league,
            "date": raw_date,
            "home": home,
            "away": away,
            "source_time_raw": raw_time,
            "source_provider": PROVIDER,
            "source_ref": {
                "provider": PROVIDER,
                "revision": revision,
                "source_sha256": sha,
                "source_path": source_path,
                "row_index": index,
                "license_class": LICENSE_CLASS,
                "license_reference": LICENSE_REFERENCE,
                "time_semantics": "RAW_CET_MINUS_1_CONVENTION_UNVERIFIED",
                "date_semantics": "SOURCE_DOCUMENTS_UTC_DATE",
                **({'utc_day_with_fixed_cet_clock':True} if league in OPENFOOTBALL_EXPANSION_ROUTES else {}),
            },
        })

    fixtures.sort(key=lambda item: (item["date"], item["source_time_raw"] or "", item["home"], item["away"]))
    return {
        "scope": "LIVE_FIXTURE_STAGING_ONLY_NOT_ADMITTED",
        "provider": PROVIDER,
        "season": season,
        "league": league,
        "source_sha256": sha,
        "fixture_candidates": fixtures,
        "outcome_observations": [],
        "fixture_count": len(fixtures),
        "license_class": LICENSE_CLASS,
        "update_cadence": "DAILY",
        "in_play": False,
    }


def parse_results_csv(
    raw: bytes,
    *,
    season: str,
    league: str,
    revision: str,
    source_path: str,
    expected_count: int | None = None,
) -> dict[str, Any]:
    """Parse a results CSV into unverified observations; never certify FINAL_90.

    OpenMatchday documents `ft_home`/`ft_away` as provider full-time scores,
    but this file alone does not establish regulation-time versus extra-time
    semantics. `kickoff_utc` is deliberately absent because the provider's
    time field uses a fixed CET-1 convention and may differ in summer.
    """
    _require_route(season, league, revision, source_path, "results")
    text = _validate_csv_bytes(raw, label="results CSV")
    rows = _read_csv_rows(text, expected_headers=EXPECTED_RESULT_HEADERS, label="results")
    _require(len(rows) <= MAX_RESULTS, "invalid result count")
    if expected_count is not None:
        _require(type(expected_count) is int and len(rows) == expected_count, "SOURCE_RESULT_COUNT_MISMATCH")

    sha = hashlib.sha256(raw).hexdigest()
    observations = []
    seen = set()
    for index, row in enumerate(rows, start=2):
        _parse_source_date(row.get("date"), season=season)
        home = _team(row.get("home"))
        away = _team(row.get("away"))
        _require(home.casefold() != away.casefold(), "same home and away team")
        raw_time = _parse_raw_time(row.get("time") or "", field="raw result time")
        gameweek = _parse_gw(row.get("gw") or "")
        _require(gameweek is not None, "missing gameweek")

        ft_home = _parse_optional_int(row.get("ft_home"), field="ft_home")
        ft_away = _parse_optional_int(row.get("ft_away"), field="ft_away")
        _require(ft_home is not None and ft_away is not None, "missing full-time score")
        ft_result = row.get("ft_result")
        _require(ft_result in ("H", "D", "A"), "invalid ft_result")
        _require(ft_result == _result_code(ft_home, ft_away), "ft_result_score_mismatch")

        optional_values = {
            field: _parse_optional_int(row.get(field), field=field)
            for field in OPTIONAL_RESULT_INTEGER_FIELDS
        }
        ht_home = optional_values["ht_home"]
        ht_away = optional_values["ht_away"]
        ht_result = row.get("ht_result") or None
        _require((ht_home is None) == (ht_away is None), "incomplete half-time score pair")
        if ht_home is None:
            _require(ht_result is None, "half-time result without half-time score")
        else:
            _require(ht_result in (None, "H", "D", "A"), "invalid ht_result")
            if ht_result is not None:
                _require(ht_result == _result_code(ht_home, ht_away), "ht_result_score_mismatch")

        if optional_values["home_shots"] is not None and optional_values["home_target"] is not None:
            _require(optional_values["home_target"] <= optional_values["home_shots"], "home_target_exceeds_shots")
        if optional_values["away_shots"] is not None and optional_values["away_target"] is not None:
            _require(optional_values["away_target"] <= optional_values["away_shots"], "away_target_exceeds_shots")
        if all(optional_values[field] is not None for field in CORNER_FIELDS):
            _require(
                optional_values["home_corners"] == optional_values["home_corners_1h"] + optional_values["home_corners_2h"]
                and optional_values["away_corners"] == optional_values["away_corners_1h"] + optional_values["away_corners_2h"],
                "corner_split_total_mismatch",
            )

        goal_minutes = row.get("goal_minutes") or None
        _require(goal_minutes is None or (
            len(goal_minutes) <= 512
            and re.fullmatch(r"\d+(?:,\d+)*", goal_minutes) is not None
        ), "invalid goal_minutes")
        source = row.get("source")
        _require(source in RESULT_SOURCES, "invalid result source")

        folded = (season, league, home.casefold(), away.casefold())
        _require(folded not in seen, "duplicate result pairing")
        seen.add(folded)
        key = _candidate_key(season, league, home, away)
        observations.append({
            "candidate_key": key,
            "season": season,
            "league": league,
            "date": row["date"],
            "home": home,
            "away": away,
            "gameweek": gameweek,
            "source_time_raw": raw_time,
            "source_score": [ft_home, ft_away],
            "source_result": ft_result,
            "source_status_raw": "ROW_IN_RESULTS_FILE",
            "state": "SCORE_SOURCE_UNVERIFIED",
            "score_semantics": "SOURCE_FULL_TIME_NOT_VERIFIED_AS_REGULATION_90",
            "official90_verified": False,
            "kickoff_utc": None,
            "kickoff_time_status": "UNVERIFIED_FIXED_CET_MINUS_1_CONVENTION",
            "source_stats": optional_values,
            "goal_minutes_raw": goal_minutes,
            "source_ref": {
                "provider": PROVIDER,
                "revision": revision,
                "source_sha256": sha,
                "source_path": source_path,
                "row_index": index,
                "source_row_provider": source,
                "license_class": LICENSE_CLASS,
                "license_reference": LICENSE_REFERENCE,
                "date_semantics": "SOURCE_DOCUMENTS_UTC_DATE",
                "time_semantics": "FIXED_CET_MINUS_1_CONVENTION_NOT_UTC_TIMESTAMP",
                "score_semantics": "SOURCE_FULL_TIME_NOT_VERIFIED_AS_REGULATION_90",
            },
        })

    observations.sort(key=lambda item: (item["date"], item["source_time_raw"] or "", item["home"], item["away"]))
    return {
        "scope": "LIVE_RESULT_STAGING_ONLY_NOT_ADMITTED",
        "provider": PROVIDER,
        "season": season,
        "league": league,
        "source_sha256": sha,
        "outcome_observations": observations,
        "result_count": len(observations),
        "score_semantics": "SOURCE_FULL_TIME_NOT_VERIFIED_AS_REGULATION_90",
        "official90": False,
        "license_class": LICENSE_CLASS,
        "update_cadence": "DAILY",
        "in_play": False,
    }


def parse_open_matchday_pair(
    fixtures_raw: bytes,
    results_raw: bytes,
    *,
    season: str,
    league: str,
    revision: str,
    fixtures_source_path: str,
    results_source_path: str,
    expected_fixture_count: int | None = None,
    expected_result_count: int | None = None,
) -> dict[str, Any]:
    """Parse both files from one pinned source revision into staging only."""
    fixtures = parse_fixture_csv(
        fixtures_raw, season=season, league=league, revision=revision,
        source_path=fixtures_source_path, expected_count=expected_fixture_count,
    )
    results = parse_results_csv(
        results_raw, season=season, league=league, revision=revision,
        source_path=results_source_path, expected_count=expected_result_count,
    )
    fixture_keys = {row["candidate_key"] for row in fixtures["fixture_candidates"]}
    result_keys = {row["candidate_key"] for row in results["outcome_observations"]}
    overlaps = sorted(fixture_keys & result_keys)
    return {
        "scope": "OPEN_MATCHDAY_DUAL_DATASET_STAGING_ONLY_NOT_ADMITTED",
        "provider": PROVIDER,
        "season": season,
        "league": league,
        "revision": revision,
        "fixture_candidates": fixtures["fixture_candidates"],
        "outcome_observations": results["outcome_observations"],
        "fixture_count": fixtures["fixture_count"],
        "result_count": results["result_count"],
        "source_sha256_by_file": {
            "fixtures": fixtures["source_sha256"],
            "results": results["source_sha256"],
        },
        "fixture_result_overlap_candidate_keys": overlaps,
        "pair_status": "REVIEW_REQUIRED" if overlaps else "PARSED_NO_OVERLAP",
        "score_semantics": "SOURCE_FULL_TIME_NOT_VERIFIED_AS_REGULATION_90",
        "official90": False,
        "license_class": LICENSE_CLASS,
        "license_reference": LICENSE_REFERENCE,
        "update_cadence": "DAILY",
        "in_play": False,
    }
