"""OpenFootball result-candidate gateway for BALL20V2.

This module is deliberately RAM-only. It extracts source score observations from
an already-authorized immutable OpenFootball snapshot and binds each candidate
to the exact commit URL, payload SHA-256 and row index. It NEVER certifies
regulation-90 semantics, retention rights, kickoff UTC, Official90 or B6.2
admission. Only a separately reviewed B62_REVIEWED_EVIDENCE_V1 record may cross
the existing B6.2 gate.
"""
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlsplit
import hashlib
import json
import re

from .openfootball_adapter import (
    FILE_CODES,
    InvalidSnapshot,
    LEAGUES,
    bad_constant,
    parse_snapshot,
    unique_object,
)

FINAL_SOURCE_STATUSES = frozenset({"finished", "ft", "final", "completed"})
# Owner_C's 19-league addendum supersedes the historic five-league cap.
# This is policy scope, not a claim that every season file exists or that a
# source score is already regulation-90 / approved for B6.2.
OWNER_OPENFOOTBALL_RESULT_LEAGUES = LEAGUES
REVISION_RE = re.compile(r"[a-f0-9]{40}\Z")


class InvalidOpenFootballResult(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise InvalidOpenFootballResult(message)


def _aware_utc(value: str) -> str:
    _require(isinstance(value, str) and 0 < len(value) <= 64, "invalid observation time")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise InvalidOpenFootballResult("invalid observation time") from exc
    _require(parsed.utcoffset() is not None, "observation time requires offset")
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")


def expected_source_url(*, season: str, league: str, revision: str) -> str:
    _require(league in LEAGUES, "unsupported OpenFootball league")
    _require(isinstance(revision, str) and REVISION_RE.fullmatch(revision) is not None,
             "immutable OpenFootball commit required")
    _require(isinstance(season, str) and re.fullmatch(r"20\d{2}-\d{2}", season) is not None,
             "invalid season")
    _require((int(season[:4]) + 1) % 100 == int(season[-2:]), "invalid season sequence")
    return (
        "https://raw.githubusercontent.com/openfootball/football.json/"
        f"{revision}/{season}/{FILE_CODES[league]}.json"
    )


def _score_extra_fields(match: dict) -> tuple[str, ...]:
    score = match.get("score")
    if isinstance(score, dict):
        # `ht` is a half-time score. Any other component is outside the
        # reviewed schema and forces manual inspection rather than inference.
        return tuple(sorted(set(score) - {"ft", "ht"}))
    return ()


def stage_result_candidates(
    raw: bytes,
    *,
    season: str,
    league: str,
    revision: str,
    source_url: str,
    observed_utc: str,
) -> dict:
    """Parse scored rows into non-admitted, in-memory review candidates.

    `observed_utc` is an ordinary process observation time only. It is not a
    trusted receipt. No evidence file, DB, cache, or raw-feed file is written.
    """
    expected_url = expected_source_url(season=season, league=league, revision=revision)
    _require(source_url == expected_url, "OpenFootball source URL does not match pinned route")
    parts = urlsplit(source_url)
    _require(parts.scheme == "https" and parts.hostname == "raw.githubusercontent.com"
             and not parts.query and not parts.fragment, "invalid OpenFootball source URL")
    observed = _aware_utc(observed_utc)

    snapshot = parse_snapshot(raw, season=season, league=league)
    try:
        document = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=unique_object,
            parse_constant=bad_constant,
        )
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise InvalidOpenFootballResult("invalid OpenFootball JSON") from exc
    rows = document["matches"]
    _require(len(rows) == len(snapshot["outcome_observations"]), "source row binding mismatch")

    candidates = []
    for index, (match, observation, fixture) in enumerate(zip(
        rows, snapshot["outcome_observations"], snapshot["fixture_candidates"]
    )):
        score = observation["source_score"]
        if score is None:
            continue

        status_raw = match.get("status")
        status_norm = status_raw.strip().casefold() if isinstance(status_raw, str) else ""
        extra_fields = _score_extra_fields(match)
        hold_reasons = []
        if league not in OWNER_OPENFOOTBALL_RESULT_LEAGUES:
            hold_reasons.append("OUTSIDE_OWNER_19_LEAGUE_OPENFOOTBALL_SCOPE")
        if status_norm not in FINAL_SOURCE_STATUSES:
            hold_reasons.append("SOURCE_STATUS_NOT_VERIFIED_FINAL")
        if extra_fields:
            hold_reasons.append("UNREVIEWED_SCORE_COMPONENTS_PRESENT")
        # Even an explicit source final label and a plain `ft` score do not
        # establish that this is regulation 90 minutes or grant retention.
        hold_reasons.extend((
            "REGULATION_90_SEMANTICS_NOT_VERIFIED",
            "KICKOFF_UTC_EVIDENCE_REQUIRED",
            "WINDOWS_DESTINATION_RETENTION_REVIEW_REQUIRED",
            "OWNER_REVIEW_REFERENCE_REQUIRED",
        ))
        source_ref = observation["source_ref"]
        _require(source_ref.get("row_index") == index, "source row index mismatch")
        _require(source_ref.get("source_path") == f"{season}/{FILE_CODES[league]}.json",
                 "source path mismatch")

        candidates.append({
            "candidate_kind": "SOURCE_SCORE_CANDIDATE",
            "candidate_key": fixture["candidate_key"],
            "season": fixture["season"],
            "league": fixture["league"],
            "source_date": fixture["date"],
            "home": fixture["home"],
            "away": fixture["away"],
            "source_score": list(score),
            "source_status": status_raw,
            "source_status_class": (
                "SOURCE_FINAL_LABEL_UNVERIFIED"
                if status_norm in FINAL_SOURCE_STATUSES
                else "SOURCE_STATUS_NOT_VERIFIED_FINAL"
            ),
            "source_revision": revision,
            "source_sha256": snapshot["source_sha256"],
            "source_row_index": index,
            "source_path": source_ref["source_path"],
            "source_reference": source_url,
            "observed_utc": observed,
            "trusted_observed_at": None,
            "kickoff_utc": None,
            "score_semantics": "UNVERIFIED_SOURCE_FULL_TIME",
            "extra_score_fields": list(extra_fields),
            "official90_verified": False,
            "retention_approved": False,
            "b62_ingest_eligible": False,
            "hold_reasons": hold_reasons,
        })

    status_counts = {}
    for candidate in candidates:
        status_counts[candidate["source_status_class"]] = (
            status_counts.get(candidate["source_status_class"], 0) + 1
        )
    return {
        "scope": "OPENFOOTBALL_RESULT_CANDIDATES_RAM_ONLY_NOT_ADMITTED",
        "provider": "openfootball",
        "season": season,
        "league": league,
        "source_revision": revision,
        "source_reference": source_url,
        "source_sha256": snapshot["source_sha256"],
        "observed_utc": observed,
        "trusted_observed_at": None,
        "candidate_count": len(candidates),
        "status_counts": status_counts,
        "official90_verified_count": 0,
        "b62_ingest_eligible_count": 0,
        "candidates": candidates,
    }


def build_b62_reviewed_record(candidate: dict, review: dict) -> dict:
    """Convert ONE candidate only after explicit human review attestations.

    This helper does not create or write B62_REVIEWED_EVIDENCE.json. The caller
    must supply actual references and review decisions. The B6.2 worker remains
    the final validator and persistence boundary.
    """
    _require(isinstance(candidate, dict) and candidate.get("candidate_kind") == "SOURCE_SCORE_CANDIDATE",
             "invalid result candidate")
    _require(isinstance(review, dict), "review decision required")
    required = {
        "candidate_key", "kickoff_utc", "rights_reference", "review_reference",
        "retention_approved", "score_semantics", "extra_time_excluded",
        "penalty_shootout_excluded",
    }
    _require(set(review) == required, "review decision fields mismatch")
    _require(review["candidate_key"] == candidate.get("candidate_key"), "review fixture mismatch")
    _require(candidate.get("league") in OWNER_OPENFOOTBALL_RESULT_LEAGUES,
             "fixture outside Owner-approved 19-league OpenFootball scope")
    _require(candidate.get("source_status_class") == "SOURCE_FINAL_LABEL_UNVERIFIED",
             "source status is not a final candidate")
    _require(not candidate.get("extra_score_fields"), "unreviewed score components")
    expected_url = expected_source_url(
        season=candidate.get("season"), league=candidate.get("league"),
        revision=candidate.get("source_revision"),
    )
    _require(candidate.get("source_reference") == expected_url,
             "candidate source provenance mismatch")
    _require(isinstance(candidate.get("source_sha256"), str)
             and re.fullmatch(r"[a-f0-9]{64}", candidate["source_sha256"]) is not None,
             "candidate source digest missing")
    _require(type(candidate.get("source_row_index")) is int and candidate["source_row_index"] >= 0,
             "candidate row provenance missing")
    _require(review["retention_approved"] is True, "retention approval required")
    _require(review["score_semantics"] == "REGULATION_90", "regulation-90 semantics review required")
    _require(review["extra_time_excluded"] is True, "extra-time exclusion review required")
    _require(review["penalty_shootout_excluded"] is True, "penalty-shootout exclusion review required")
    for field in ("rights_reference", "review_reference"):
        value = review[field]
        _require(isinstance(value, str) and value.strip() and value == value.strip()
                 and len(value) <= 1000 and value.upper() not in {"TEST_ONLY", "TBD", "TODO", "UNKNOWN"}
                 and "example.invalid" not in value.lower(), f"{field} required")
    rights = review["rights_reference"]
    _require(rights == (
        "https://github.com/openfootball/football.json/blob/"
        f"{candidate['source_revision']}/LICENSE.md"
    ), "rights reference must pin the exact OpenFootball revision license")
    kickoff = _aware_utc(review["kickoff_utc"])
    observed = _aware_utc(candidate["observed_utc"])
    from datetime import timedelta
    k = datetime.fromisoformat(kickoff)
    o = datetime.fromisoformat(observed)
    _require(o >= k + timedelta(minutes=90), "result observed before kickoff plus 90 minutes")
    score = candidate.get("source_score")
    _require(isinstance(score, list) and len(score) == 2
             and all(type(x) is int and 0 <= x <= 100 for x in score), "invalid source score")
    _require(candidate.get("source_reference", "").startswith("https://raw.githubusercontent.com/openfootball/football.json/"),
             "invalid source reference")
    return {
        "fixture_id": candidate["candidate_key"],
        "season": candidate["season"],
        "league": candidate["league"],
        "home": candidate["home"],
        "away": candidate["away"],
        "source_date": candidate["source_date"],
        "kickoff_utc": kickoff,
        "observed_utc": observed,
        "kind": "FINAL_90",
        "source_reference": candidate["source_reference"],
        "rights_reference": review["rights_reference"],
        "review_reference": review["review_reference"],
        "retention_approved": True,
        "score90": list(score),
    }
