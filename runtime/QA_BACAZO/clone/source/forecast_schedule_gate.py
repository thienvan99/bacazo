"""QA Owner-view forecast gating. No changes to SCORELINE-01 or admission.

An explicit-offset or accepted kickoff supplement is usable as a true timestamp
for preview timing. A league-local / published fixed-CET *display reference*
remains explicitly UNVERIFIED; it only permits a provisional, pre-kickoff QA
preview when at least two hours remain. This gate NEVER supplies a trusted
kickoff to B6.1/B6.2, never turns a result into a pre-match prediction, and
never rewrites the original fixture.
"""
from datetime import datetime, timedelta
import re
from online_preview import eligible, ICT
from kickoff_time import explicit

REFERENCE_SAFETY_MARGIN = timedelta(hours=2)
_DAY = re.compile(r'20\d\d-\d\d-\d\d\Z')
_HMS = re.compile(r'(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d\Z')


def eligibility(fixture, now, *, allow_reference=False, allow_qa_same_day_analysis=False):
    """Return (upcoming|pending|elapsed, non-admission QA time-basis)."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('AWARE_FORECAST_CLOCK_REQUIRED')
    gate = eligible(fixture, now)
    kind = fixture.get('calendar_kind')
    if kind in ('CONFLICT', 'INACTIVE') or fixture.get('time_status') == 'CONFLICT':
        return 'pending', 'BLOCKED_CALENDAR'
    if fixture.get('source_provider') == 'sportstatsapi':
        return gate, 'SOURCE_OFFSET' if fixture.get('kickoff_utc') else 'SOURCE_STATE'
    # Evidence is checked for freshness and fixture binding in attach_calendar.
    # Use a local copy, not a modified source fixture or fabricated kickoff UTC.
    if kind == 'SUPPLEMENTED':
        raw = fixture.get('calendar_kickoff_utc')
        k = explicit(raw[:10], raw[11:]) if isinstance(raw, str) and len(raw) > 11 and raw[10] == 'T' else None
        if k is not None:
            return eligible(dict(fixture, kickoff_utc=raw), now), 'SUPPLEMENTED_OFFSET_PREVIEW'
        return 'pending', 'INVALID_SUPPLEMENT'
    if gate == 'elapsed' and not (allow_reference and allow_qa_same_day_analysis and kind == 'LOCAL_ASSUMPTION'):
        return gate, 'SOURCE_ELAPSED'
    # A published reference is not verified. In QA-only mode, use it
    # conservatively for *both* future-day and same-day candidates so that a
    # stale reference cannot be bypassed by the broad source-date gate.
    # Never allow this path when the daily-review store is connected.
    if allow_reference and kind == 'LOCAL_ASSUMPTION':
        day = fixture.get('calendar_date_ict')
        clock = fixture.get('calendar_time_ict')
        if isinstance(day, str) and _DAY.fullmatch(day) and isinstance(clock, str) and _HMS.fullmatch(clock):
            try:
                local = datetime.fromisoformat(day + 'T' + clock).replace(tzinfo=ICT)
            except ValueError:
                return 'pending', 'INVALID_REFERENCE_CLOCK'
            local_now = now.astimezone(ICT)
            if local - local_now > REFERENCE_SAFETY_MARGIN:
                return 'upcoming', 'UNVERIFIED_REFERENCE_QA_ONLY'
            # Explicit QA-only analysis, NEVER a pre-kickoff prediction. The
            # fixture must be on the current Vietnam date and have no known
            # result (checked by the Owner view). This path is disabled in
            # production and B6 review by the caller.
            if allow_qa_same_day_analysis and local.date() == local_now.date():
                return ('qa_analysis', 'RETROSPECTIVE_QA_ONLY' if local <= local_now
                        else 'NEAR_KICKOFF_QA_ANALYSIS_ONLY')
        return 'pending', 'REFERENCE_NOT_SAFELY_FUTURE'
    if gate == 'elapsed':
        return gate, 'SOURCE_ELAPSED'
    if gate == 'upcoming':
        return gate, 'SOURCE_OFFSET' if kind == 'SOURCE_OFFSET' else 'SOURCE_DAY_ONLY'
    return gate, 'UNVERIFIED_NO_ELIGIBLE_KICKOFF'
