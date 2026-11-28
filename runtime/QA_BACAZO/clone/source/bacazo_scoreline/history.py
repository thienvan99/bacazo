from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterable
import gzip
import hashlib
import json
import unicodedata
import zipfile


EXPECTED_ARCHIVE_SHA256 = {
    "history10giai.zip": "18cdd20a1b771fd5ca30158c34ddae3159e39331c4269b3605c84b7b232b6d45",
    "history10giai_nhom2.zip": "89164fd2d3d5a580a7d60f9282d2a237eda63d73210ec3d70a554c545da211a6",
}


OPENFOOTBALL_74_ARCHIVE = 'OPENFOOTBALL_74_20230101_20261127.zip'
OPENFOOTBALL_74_SHA256 = '7688e8143d68f55cb42472a6ea9681258e201a5f4b6eb1edcca44ee2f27c186a'
LEGACY_SUPPLEMENT_ARCHIVE = 'history10giai_nhom2.zip'
EXPANSION_FILE = 'openfootball_expansion_history.json.gz'
EXPANSION_SHA256 = 'c190f28ed60d86ce55795930d119ee06da895b7f9fa3932e55865ec101b7c255'


def normalize_team_name(value: str) -> str:
    """Conservative exact-name normalization; deliberately does not fuzzy-match."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Tên đội không được để trống.")
    value = unicodedata.normalize("NFC", " ".join(value.strip().split()))
    return value.casefold()


def parse_iso_date(value: str | date) -> date:
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValueError("Ngày phải là date hoặc chuỗi YYYY-MM-DD.")
    try:
        return date.fromisoformat(value[:10])
    except ValueError as exc:
        raise ValueError(f"Ngày không hợp lệ: {value!r}; yêu cầu YYYY-MM-DD.") from exc


@dataclass(frozen=True)
class MatchRecord:
    league_code: str
    match_date: date
    home_team: str
    away_team: str
    home_goals: int
    away_goals: int
    season: str | None = None
    source: str = "HISTORY_ZIP"

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (
            self.league_code,
            self.match_date.isoformat(),
            normalize_team_name(self.home_team),
            normalize_team_name(self.away_team),
        )

    @classmethod
    def from_openfootball(cls, league_code: str, row: dict[str, Any]) -> "MatchRecord | None":
        if not isinstance(row, dict):
            return None
        score = row.get("score")
        ft = score.get("ft") if isinstance(score, dict) else None

        # Strictly accept only score.ft = [non-negative integer, non-negative integer].
        # In particular, missing score.ft is NOT interpreted as 0-0.
        if (
            not isinstance(ft, list)
            or len(ft) != 2
            or any(type(v) is not int or v < 0 for v in ft)
        ):
            return None

        try:
            match_date = parse_iso_date(row.get("date"))
            home = row.get("team1")
            away = row.get("team2")
            normalize_team_name(home)
            normalize_team_name(away)
        except (ValueError, TypeError):
            return None

        if normalize_team_name(home) == normalize_team_name(away):
            return None

        return cls(
            league_code=str(league_code),
            match_date=match_date,
            home_team=" ".join(home.strip().split()),
            away_team=" ".join(away.strip().split()),
            home_goals=ft[0],
            away_goals=ft[1],
            season=row.get("season"),
            source="HISTORY_ZIP",
        )


class HistoryStore:
    """In-memory, league-isolated history index."""

    def __init__(self) -> None:
        self.matches_by_league: dict[str, list[MatchRecord]] = {}
        self.league_names: dict[str, str] = {}
        self.competition_kinds: dict[str, str] = {}
        self.revision = 0
        self.expansion_status = "NOT_CONFIGURED"
        self.archive_hashes: dict[str, str] = {}
        self.source_revisions: dict[str, str] = {}
        self.rejected_by_league: dict[str, int] = {}
        self.conflicting_keys: set[tuple[str, str, str, str]] = set()
        self._records: dict[tuple[str, str, str, str], MatchRecord] = {}

    @classmethod
    def from_archives(
        cls,
        archive_paths: Iterable[str | Path],
        *,
        verify_sha256: bool = True,
        expected_leagues: int = 20,
    ) -> "HistoryStore":
        store = cls()
        seen_codes: set[str] = set()

        for archive_path in archive_paths:
            path = Path(archive_path)
            if not path.is_file():
                raise FileNotFoundError(f"Không tìm thấy gói lịch sử: {path}")

            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            store.archive_hashes[path.name] = digest

            if verify_sha256:
                known = set(EXPECTED_ARCHIVE_SHA256.values())
                if digest not in known:
                    raise ValueError(
                        f"Sai SHA-256 hoặc file lịch sử đã thay đổi: {path.name}. "
                        f"SHA hiện tại: {digest}. Nếu anh chủ động cập nhật nguồn, "
                        "hãy kiểm tra dữ liệu rồi gọi verify_sha256=False."
                    )

            with zipfile.ZipFile(path, "r") as zf:
                member = "history/all_10_leagues.json"
                if member not in zf.namelist():
                    raise ValueError(f"{path.name} thiếu {member}")
                raw = zf.read(member)
                payload = json.loads(raw.decode("utf-8"))

            if not isinstance(payload, dict) or not isinstance(payload.get("leagues"), list):
                raise ValueError(f"Cấu trúc all_10_leagues.json không hợp lệ: {path.name}")

            store.source_revisions[path.name] = str(payload.get("source_revision", ""))

            for league in payload["leagues"]:
                if not isinstance(league, dict):
                    continue
                code = str(league.get("league_code", "")).strip()
                if not code:
                    continue
                if code in seen_codes:
                    raise ValueError(f"Mã giải bị trùng giữa hai gói: {code}")
                seen_codes.add(code)
                store.league_names[code] = str(league.get("name") or code)
                store.competition_kinds[code] = "club_league"
                rejected = 0
                for row in league.get("matches", []):
                    record = MatchRecord.from_openfootball(code, row)
                    if record is None:
                        rejected += 1
                        continue
                    store._insert_record(record)
                store.rejected_by_league[code] = rejected

        store._rebuild_index()

        if expected_leagues is not None and len(store.league_names) != expected_leagues:
            raise ValueError(
                f"Yêu cầu {expected_leagues} giải nhưng nạp được {len(store.league_names)} giải."
            )
        return store

    @classmethod
    def from_openfootball74(cls, data_dir: Path, *, verify_sha256: bool = True) -> "HistoryStore":
        store = cls()
        path = data_dir / OPENFOOTBALL_74_ARCHIVE
        with path.open('rb') as stream:
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
            history_hash = digest.hexdigest()
            if verify_sha256 and history_hash != OPENFOOTBALL_74_SHA256:
                raise ValueError('OPENFOOTBALL_74_HISTORY_SHA256_MISMATCH')
            stream.seek(0)
            with zipfile.ZipFile(stream) as archive:
                members = [name for name in archive.namelist() if name.endswith('/history/all_74_competitions.json')]
                if len(members) != 1:
                    raise ValueError('OPENFOOTBALL_74_HISTORY_MEMBER_INVALID')
                payload = json.loads(archive.read(members[0]))
        competitions = payload['competitions']
        if payload['schema_version'] != '2.0' or len(competitions) != 74:
            raise ValueError('OPENFOOTBALL_74_HISTORY_SCHEMA_INVALID')
        store.archive_hashes[path.name] = history_hash
        for league in competitions:
            code = league['competition_id']
            if code in store.league_names:
                raise ValueError('OPENFOOTBALL_74_HISTORY_LEAGUE_DUPLICATE')
            kind = league['kind']
            store.league_names[code] = league['name']
            store.competition_kinds[code] = kind
            rejected = 0
            for row in league['matches']:
                eligible = (kind == 'club_league'
                            and row['eligible_for_90_minute_target'] is True
                            and row['status'] == 'result_recorded'
                            and row['team_order'] == 'home_away_as_recorded'
                            and row['score_scope'] in ('regulation', 'after_extra_time'))
                record = MatchRecord.from_openfootball(code, row) if eligible else None
                if record is None:
                    rejected += 1
                else:
                    store._insert_record(record)
            store.rejected_by_league[code] = rejected

        # Preserve the R41 Austrian second division from its pinned data archive.
        # The same new formula is used for it. Do not mix histories for common leagues.
        code = 'at.2'
        if code not in store.league_names:
            legacy = cls.from_archives([data_dir / LEGACY_SUPPLEMENT_ARCHIVE],
                                       verify_sha256=verify_sha256, expected_leagues=10)
            store.league_names[code] = legacy.league_names[code]
            store.competition_kinds[code] = legacy.competition_kinds[code]
            store.rejected_by_league[code] = legacy.rejected_by_league[code]
            store.archive_hashes.update(legacy.archive_hashes)
            store.source_revisions.update(legacy.source_revisions)
            for record in legacy.matches_by_league[code]:
                store._insert_record(record)
            store.conflicting_keys.update(key for key in legacy.conflicting_keys if key[0] == code)
        store._load_expansion(data_dir / EXPANSION_FILE, verify_sha256)
        store._rebuild_index()
        return store

    def _load_expansion(self, path, verify_sha256):
        """Load separate club history into RAM without replacing the original 74 competitions."""
        try:
            raw=path.read_bytes()
            digest=hashlib.sha256(raw).hexdigest()
            if verify_sha256 and digest!=EXPANSION_SHA256:
                raise ValueError('expansion SHA-256')
            payload=json.loads(gzip.decompress(raw))
            if payload['schema']!='BACAZO_OPENFOOTBALL_EXPANSION_V1':
                raise ValueError('expansion schema')
            snapshot=parse_iso_date(payload['snapshot_date'])
            checked={}
            seen=set()
            for code,league in payload['leagues'].items():
                if code in self.league_names or not code.strip() or not league['name'].strip():
                    raise ValueError('expansion league identity')
                records=[]
                for day,home,away,hg,ag in league['matches']:
                    row=MatchRecord.from_openfootball(code,{'date':day,'team1':home,'team2':away,'score':{'ft':[hg,ag]}})
                    if row is None or row.key in seen or row.match_date>=snapshot:
                        raise ValueError('expansion match identity')
                    seen.add(row.key)
                    records.append(row)
                if len(records)<30:
                    raise ValueError('expansion match count')
                kind=league.get('kind','club_league')
                if kind not in ('club_league','club_league_phase'):
                    raise ValueError('expansion competition scope')
                checked[code]=(league['name'],kind,records)
            if not checked:
                raise ValueError('expansion empty')
        except FileNotFoundError:
            return
        except (ValueError,OSError,EOFError,KeyError,TypeError,AttributeError):
            self.expansion_status='INVALID'
            return
        for code,(label,kind,records) in checked.items():
            self.league_names[code]=label
            self.competition_kinds[code]=kind
            for row in records:
                self._insert_record(row)
        self.archive_hashes[path.name]=digest
        self.expansion_status='READY'

    def _insert_record(self, record: MatchRecord) -> str:
        key = record.key
        if key in self.conflicting_keys:
            return "conflict"
        old = self._records.get(key)
        if old is None:
            self._records[key] = record
            return "added"
        if (old.home_goals, old.away_goals) == (record.home_goals, record.away_goals):
            return "duplicate"
        # Conflicting result for the same fixture: exclude it rather than choosing one.
        self._records.pop(key, None)
        self.conflicting_keys.add(key)
        return "conflict"

    def _rebuild_index(self) -> None:
        grouped: dict[str, list[MatchRecord]] = {}
        for record in self._records.values():
            grouped.setdefault(record.league_code, []).append(record)
        for code in grouped:
            grouped[code].sort(key=lambda m: (m.match_date, m.home_team, m.away_team))
        self.matches_by_league = grouped
        self.revision += 1

    def add_completed_matches(self, rows: Iterable[dict[str, Any]]) -> dict[str, int]:
        """Append completed live results to RAM. Caller must pass trusted, completed results."""
        counts = {"added": 0, "duplicate": 0, "conflict": 0, "rejected": 0}
        for row in rows:
            if not isinstance(row, dict):
                counts["rejected"] += 1
                continue
            code = str(row.get("league_code", "")).strip()
            if code not in self.league_names or self.competition_kinds.get(code)=="national_tournament":
                counts["rejected"] += 1
                continue

            # Accept either OpenFootball-shaped rows or normalized backend rows.
            if "score" in row:
                parsed = MatchRecord.from_openfootball(code, row)
            else:
                try:
                    home = row.get("home_team")
                    away = row.get("away_team")
                    hg = row.get("home_goals")
                    ag = row.get("away_goals")
                    if type(hg) is not int or type(ag) is not int or hg < 0 or ag < 0:
                        raise ValueError("Tỷ số không hợp lệ")
                    normalize_team_name(home)
                    normalize_team_name(away)
                    if normalize_team_name(home) == normalize_team_name(away):
                        raise ValueError("Hai đội trùng nhau")
                    parsed = MatchRecord(
                        league_code=code,
                        match_date=parse_iso_date(row.get("date")),
                        home_team=" ".join(home.strip().split()),
                        away_team=" ".join(away.strip().split()),
                        home_goals=hg,
                        away_goals=ag,
                        season=row.get("season"),
                        source=str(row.get("source", "LIVE_CAPTURE")),
                    )
                except (ValueError, TypeError, AttributeError):
                    parsed = None

            if parsed is None:
                counts["rejected"] += 1
                continue
            result = self._insert_record(parsed)
            counts[result] += 1

        self._rebuild_index()
        return counts

    def summary(self) -> dict[str, Any]:
        leagues = []
        for code in sorted(self.league_names):
            matches = self.matches_by_league.get(code, [])
            leagues.append({
                "league_code": code,
                "league_name": self.league_names[code],
                "competition_kind": self.competition_kinds.get(code, "club_league"),
                "valid_matches": len(matches),
                "first_result_date": matches[0].match_date.isoformat() if matches else None,
                "last_result_date": matches[-1].match_date.isoformat() if matches else None,
                "rejected_rows": self.rejected_by_league.get(code, 0),
            })
        return {
            "league_count": len(self.league_names),
            "expansion_status": self.expansion_status,
            "valid_match_count": sum(len(v) for v in self.matches_by_league.values()),
            "conflicting_fixture_count": len(self.conflicting_keys),
            "archive_hashes": dict(self.archive_hashes),
            "source_revisions": dict(self.source_revisions),
            "leagues": leagues,
        }


def load_history_archives(
    archive_paths: Iterable[str | Path],
    *,
    verify_sha256: bool = True,
    expected_leagues: int = 20,
) -> HistoryStore:
    return HistoryStore.from_archives(
        archive_paths,
        verify_sha256=verify_sha256,
        expected_leagues=expected_leagues,
    )
