'use strict';

(() => {
  const base = new URL('../data/review/', location.href);
  const cache = new Map();
  const KEYS = ['home_win', 'draw', 'away_win'];

  function get(name, revision) {
    const now = Date.now();
    let entry = cache.get(name);
    if (!entry || entry.revision !== revision || (name === 'index' && now - entry.fetchedAt >= 60000)) {
      const url = new URL(name + '.json', base);
      if (revision) url.searchParams.set('v', revision);
      entry = {revision, fetchedAt: now};
      entry.pending = fetch(url, {cache: 'no-cache'}).then(response => {
        if (!response.ok) throw Error('Unable to read review data');
        return response.json();
      }).catch(error => {
        if (cache.get(name) === entry) cache.delete(name);
        throw error;
      });
      cache.set(name, entry);
    }
    return entry.pending;
  }

  function summarize(rows, totalsByDay) {
    const verified = rows.filter(row => row.status === 'REVIEWED_FINAL_90');
    const locked = rows.filter(row => row.has_prediction).length;
    const totals = {
      locked, with_prediction: locked, scored: verified.length,
      excluded: rows.filter(row => row.status === 'EXCLUDED').length,
      pending: rows.filter(row => row.has_prediction && !['REVIEWED_FINAL_90', 'EXCLUDED'].includes(row.status)).length,
      no_prediction: rows.length - locked,
      correct_1x2: verified.filter(row => row.correct_1x2 === true).length,
      top1: verified.filter(row => row.rank === 1).length,
      top2: verified.filter(row => [1, 2].includes(row.rank)).length,
      top3: verified.filter(row => [1, 2, 3].includes(row.rank)).length
    };
    let n = 0;
    let brier = 0;
    let loss = 0;
    if (totalsByDay) {
      for (const day of totalsByDay) {
        if (!day.scored || day.brier == null || day.log_loss == null) continue;
        n += day.scored;
        brier += day.brier * day.scored;
        loss += day.log_loss * day.scored;
      }
    } else {
      for (const row of verified) {
        if (!row.prediction_probabilities || !row.score90) continue;
        const [home, away] = row.score90;
        const actual = home > away ? 'home_win' : home < away ? 'away_win' : 'draw';
        const p = row.prediction_probabilities;
        n++;
        for (const key of KEYS) brier += (p[key] - Number(key === actual)) ** 2;
        loss -= Math.log(Math.max(1e-15, p[actual]));
      }
    }
    return {...totals, brier: n ? brier / n : null, log_loss: n ? loss / n : null};
  }

  function ordered(rows, sort) {
    const [field, order] = sort.split('_');
    const direction = order === 'asc' ? 1 : -1;
    const key = {home: 'home_win', draw: 'draw', away: 'away_win'}[field];
    const time = row => [row.period_id, row.kickoff_utc || ''].join('\0');
    const identity = row => [time(row), row.league, row.home, row.away].join('\0');
    const lexical = (a, b) => a < b ? -1 : a > b ? 1 : 0;
    return [...rows].sort((a, b) => {
      let result;
      if (field === 'date') {
        result = direction * lexical(time(a), time(b));
      } else {
        const first = a.prediction_probabilities?.[key];
        const second = b.prediction_probabilities?.[key];
        if (first == null || second == null) result = Number(first == null) - Number(second == null);
        else result = direction * (first - second);
      }
      return result || lexical(identity(a), identity(b));
    });
  }

  async function read(query) {
    const index = await get('index');
    const end = query.get('end') || index.today;
    const duration = Number(query.get('days') || 1);
    const startDate = new Date(end + 'T00:00:00Z');
    startDate.setUTCDate(startDate.getUTCDate() - duration + 1);
    const start = startDate.toISOString().slice(0, 10);
    const days = index.days.filter(day => day >= start && day <= end);
    const snapshots = await Promise.all(days.map(day => get(day, index.published_utc)));
    const leagues = [...new Set(snapshots.flatMap(day => day.rows.map(row => row.league)))].sort();
    const selectedLeague = query.get('league');
    const league = leagues.includes(selectedLeague) ? selectedLeague : 'all';
    const status = query.get('status') || 'all';
    const quality = query.get('quality') || 'all';
    const selects = row => (league === 'all' || row.league === league)
      && (status === 'all' || row.status === status)
      && (quality === 'all' || row.quality === quality);
    const rows = snapshots.flatMap(day => day.rows.filter(selects));
    const stats = summarize(rows, [league, status, quality].every(v => v === 'all')
      ? snapshots.map(day => day.totals) : null);
    const periods = snapshots.map(day => {
      const kept = day.rows.filter(selects);
      return {
        ...day.period,
        locked_count: kept.filter(row => row.has_prediction).length,
        unknown_time_count: kept.filter(row => !row.kickoff_utc).length,
        source_count: kept.some(row => row.status === 'REVIEWED_FINAL_90') ? day.period.source_count : 0
      };
    }).reverse();
    if (!periods.some(period => period.period_id === end)) {
      periods.unshift({period_id: end, status: 'SUMMARY', locked_count: 0, unknown_time_count: 0, source_count: 0});
    }
    const page = Math.max(Number(query.get('page')) || 1, 1);
    const orderedRows = ordered(rows, query.get('sort') || 'home_desc');
    return {
      totals: stats, periods, leagues, page, page_size: 100, row_count: rows.length,
      rows: orderedRows.slice((page - 1) * 100, page * 100),
      history_added_count: 0, audit_events: [],
      storage: {status: 'Bản dữ liệu ngày ' + index.today, last_error: null}
    };
  }

  window.bacazoReview = {read};
})();
