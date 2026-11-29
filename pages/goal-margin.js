'use strict';

window.bacazoScoreAnalysis = (panel, prediction, element) => {
  const {score_matrix_mass: mass, one_goal_win: one} = prediction;
  if (!one || !Number.isFinite(mass) || mass <= 0) return;

  // Only build the visible cells when the user views a fixture.
  const {home: lambdaHome, away: lambdaAway} = prediction.expected_goals;
  const rho = prediction.model.distribution === 'POISSON_DIXON_COLES' ? prediction.model.rho : 0;
  const poisson = lambda => {
    const values = [Math.exp(-lambda)];
    for (let i = 1; i <= 5; i++) values.push(values[i - 1] * lambda / i);
    return values;
  };
  const homeGoals = poisson(lambdaHome);
  const awayGoals = poisson(lambdaAway);
  const delta = -rho * lambdaHome * lambdaAway * homeGoals[0] * awayGoals[0];
  const grid = homeGoals.map((h, hg) => awayGoals.map((a, ag) => {
    const adjustment = hg < 2 && ag < 2 ? (hg === ag ? delta : -delta) : 0;
    return (h * a + adjustment) / mass;
  }));
  const displayed = grid.flat();
  if (displayed.some(value => !Number.isFinite(value) || value < 0 || value > 1)) return;
  const outside = 1 - displayed.reduce((sum, value) => sum + value, 0);
  const {home_win: home, draw, away_win: away} = prediction.probabilities_1x2;
  const margins = [
    ['Chủ nhà thắng từ 2 bàn', home - one.home],
    ['Chủ nhà thắng đúng 1 bàn', one.home],
    ['Hòa', draw],
    ['Khách thắng đúng 1 bàn', one.away],
    ['Khách thắng từ 2 bàn', away - one.away],
  ];
  if (margins.some(([, value]) => !Number.isFinite(value) || value < -1e-7 || value > 1)) return;

  const formatter = new Intl.NumberFormat('vi-VN', {
    style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1,
  });
  const percent = value => value > 0 && value < 0.0005 ? '<0,1%' : formatter.format(Math.max(0, value));
  const section = element('section', null, panel, 'score-analysis');
  const title = element('h3', 'Phân tích tỷ số sau 90 phút', section);
  title.id = 'score-analysis-heading';
  section.setAttribute('aria-labelledby', title.id);

  const layout = element('div', null, section, 'score-analysis-layout');
  const matrix = element('div', null, layout, 'score-analysis-matrix');
  const table = element('table', null, matrix);
  element('caption', 'Xác suất tỷ số theo số bàn của mỗi đội', table);
  const head = element('tr', null, element('thead', null, table));
  element('th', 'Chủ / Khách', head);
  grid.forEach((_, i) => { element('th', String(i), head).scope = 'col'; });
  const body = element('tbody', null, table);
  const best = prediction.top_scores[0];
  const max = Math.max(...displayed);
  grid.forEach((scores, hg) => {
    const row = element('tr', null, body);
    element('th', String(hg), row).scope = 'row';
    scores.forEach((chance, ag) => {
      const highest = hg === best.home_goals && ag === best.away_goals;
      const cell = element('td', percent(chance), row, highest ? 'score-analysis-best' : '');
      cell.style.setProperty('--score-intensity', String(0.10 + 0.58 * Math.sqrt(chance / max)));
      cell.setAttribute('aria-label', `${hg}–${ag}, ${percent(chance)}`);
    });
  });
  element('p', 'Ít nhất một đội ghi từ ' + grid.length + ' bàn · ' + percent(outside), matrix, 'score-analysis-note');

  const side = element('aside', null, layout, 'score-analysis-summary');
  const highlight = element('div', null, side, 'score-analysis-highlight');
  element('p', 'Tỷ số có xác suất cao nhất', highlight);
  const value = element('div', null, highlight, 'score-analysis-highlight-value');
  element('strong', best.home_goals + ' – ' + best.away_goals, value);
  element('span', percent(best.probability), value);

  element('h4', 'Cách biệt bàn thắng', side);
  const list = element('dl', null, side, 'score-analysis-margins');
  for (const [label, chance] of margins) {
    const item = element('div', null, list);
    element('dt', label, item);
    element('dd', percent(chance), item);
  }

  const sources = element('div', null, section, 'score-analysis-links');
  const history = element('a', 'Kiểm định dữ liệu quá khứ', sources);
  history.href = 'data/model-evaluation.json';
  const live = element('a', 'So sánh trên lịch thực tế', sources);
  live.href = 'data/model-comparison.json';
};
