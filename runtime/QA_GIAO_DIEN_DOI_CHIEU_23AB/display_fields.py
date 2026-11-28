# -*- coding: utf-8 -*-
"""Only append display-oriented fields, using verified immutable forecast/result rows.
No changes to 1X2, Top3, Brier, LogLoss or QA admission decisions.
"""
from __future__ import annotations


def _key(row):
    return (row.get('day_ict',row.get('period_id')),
            row.get('league_name',row.get('league')),
            row.get('home'),row.get('away'),row.get('kickoff_utc'))


def enrich(report, old, qa24, daily):
    rows=report.get('rows',[])
    days={r.get('period_id') for r in rows if r.get('has_prediction')}
    forecast={};results={}
    for day in days:
        if not day:continue
        if day=='2026-11-22':
            predictions, actual=old.read_pair(day)
            ps=predictions['rows']; rs=actual['rows']
        elif day=='2026-11-24':
            predictions, actual=qa24.read_results(day)
            ps=predictions['rows'];rs=list(actual.values())
        else:
            ps=daily.rows_for(day)
            rs=daily.rows_for(day,'result')
        # Legacy rows take precedence; include independent additional daily rows.
        if day in ('2026-11-22','2026-11-24'):
            ps=list(ps)+[p for p in daily.rows_for(day) if _key(p) not in {_key(v) for v in ps}]
            rs=list(rs)+[r for r in daily.rows_for(day,'result') if _key(r) not in {_key(v) for v in rs}]
        for p in ps:
            k=_key(p)
            if k in forecast:raise ValueError('AMBIGUOUS_FORECAST_DISPLAY_MATCH')
            forecast[k]=p
        for r in rs:
            k=_key(r)
            if k in results:raise ValueError('AMBIGUOUS_RESULT_DISPLAY_MATCH')
            results[k]=r
    decorated=[]
    for original in rows:
        r=dict(original)
        p=forecast.get(_key(r))
        if p and r.get('has_prediction'):
            probs=p['probabilities_1x2']
            pick=max(probs,key=probs.get)
            r['prediction_1x2']={'home_win':'1','draw':'X','away_win':'2'}[pick]
            r['prediction_probabilities']={k:probs[k] for k in ('home_win','draw','away_win')}
            r['prediction_top3']=[score['score'] for score in p['top_scores']]
        else:
            r['prediction_1x2']=None
            r['prediction_probabilities']=None
            r['prediction_top3']=[]
        a=results.get(_key(r)) if r.get('status')=='REVIEWED_FINAL_90' else None
        r['result_sources']=[ref['name'] for ref in a.get('source_refs',[])] if a else []
        r['result_verification']=a.get('verification') if a else None
        decorated.append(r)
    out=dict(report)
    out['rows']=decorated
    return out


def sort_review_rows(rows, sort='home_desc'):
    """Display order only; apply to all filtered rows before pagination."""
    field,direction=sort.split('_')
    ordered=sorted(rows,key=lambda r:(r.get('period_id') or '',r.get('kickoff_utc') or '',r.get('league') or '',r.get('home') or '',r.get('away') or ''))
    if field=='date':
        return sorted(ordered,key=lambda r:(r.get('period_id') or '',r.get('kickoff_utc') or ''),reverse=direction=='desc')
    key={'home':'home_win','draw':'draw','away':'away_win'}[field]
    def value(r):
        return (r.get('prediction_probabilities') or {}).get(key)
    present=[r for r in ordered if value(r) is not None]
    missing=[r for r in ordered if value(r) is None]
    return sorted(present,key=value,reverse=direction=='desc')+missing
