'use strict';

(() => {
  const outcomeKeys = ['home_win', 'draw', 'away_win'];
  const percent = new Intl.NumberFormat('vi-VN', {
    style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1,
  });
  const goals = new Intl.NumberFormat('vi-VN', {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  });

  function poisson(lambda) {
    const values = [Math.exp(-lambda)];
    let sum = values[0];
    for (let k = 1; k <= 2 || 1 - sum > 5e-12; k++) {
      const p = values[k - 1] * lambda / k;
      values.push(p);
      sum += p;
    }
    return {values, sum};
  }

  function independentForecast(expected) {
    const {home, away} = expected || {};
    if (![home, away].every(value => Number.isFinite(value) && value > 0 && value <= 10)) return null;

    const homeDist = poisson(home);
    const awayDist = poisson(away);
    const mass = homeDist.sum * awayDist.sum;
    const outcomes = {home_win: 0, draw: 0, away_win: 0};
    const scores = [];
    homeDist.values.forEach((h, hg) => {
      awayDist.values.forEach((a, ag) => {
        const p = h * a / mass;
        outcomes[outcomeKeys[hg > ag ? 0 : hg === ag ? 1 : 2]] += p;
        scores.push({hg, ag, p});
      });
    });
    scores.sort((a, b) => b.p - a.p || a.hg - b.hg || a.ag - b.ag);
    return {home, away, outcomes, scores: scores.slice(0, 3)};
  }

  function labeledValue(list, label, value, element) {
    const row = element('div', null, list);
    element('dt', label, row);
    element('dd', value, row);
  }

  window.bacazoPoissonForecast = (panel, fixture, prediction, element) => {
    const heading = element('h2', 'Dự báo Poisson', panel);
    heading.id = 'poisson-forecast-heading';
    panel.setAttribute('aria-labelledby', heading.id);
    element('p', 'Poisson độc lập · Bàn thắng kỳ vọng từ R41', panel, 'poisson-forecast-meta');

    if (!fixture) {
      element('p', 'Chọn một trận để xem dự báo.', panel, 'muted');
      return;
    }
    element('p', fixture.home + ' – ' + fixture.away, panel, 'poisson-forecast-match');

    const result = independentForecast(prediction?.expected_goals);
    if (!result) {
      element('p', 'Chưa có bàn thắng kỳ vọng cho trận này.', panel, 'muted');
      return;
    }

    const probabilities = element('dl', null, panel, 'poisson-forecast-probs');
    labeledValue(probabilities, 'Chủ nhà thắng', percent.format(result.outcomes.home_win), element);
    labeledValue(probabilities, 'Hòa', percent.format(result.outcomes.draw), element);
    labeledValue(probabilities, 'Khách thắng', percent.format(result.outcomes.away_win), element);

    element('h3', 'Tỷ số có xác suất cao nhất', panel);
    const scores = element('dl', null, panel, 'poisson-forecast-scores');
    for (const {hg, ag, p} of result.scores) {
      labeledValue(scores, hg + ' – ' + ag, percent.format(p), element);
    }

    element('h3', 'Bàn thắng kỳ vọng', panel);
    const expected = element('dl', null, panel, 'poisson-forecast-goals');
    labeledValue(expected, 'Chủ nhà', goals.format(result.home), element);
    labeledValue(expected, 'Khách', goals.format(result.away), element);
    labeledValue(expected, 'Tổng', goals.format(result.home + result.away), element);
  };
})();
