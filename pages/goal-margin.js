'use strict';

window.bacazoGoalMargin = (panel, prediction, element) => {
  const one = prediction.one_goal_win;
  if (!one) return;
  const {home_win: home, draw, away_win: away} = prediction.probabilities_1x2;
  const margins = [
    ['Chủ nhà thắng từ 2 bàn', home - one.home],
    ['Chủ nhà thắng đúng 1 bàn', one.home],
    ['Hòa', draw],
    ['Khách thắng đúng 1 bàn', one.away],
    ['Khách thắng từ 2 bàn', away - one.away],
  ];
  if (margins.some(([, p]) => !Number.isFinite(p) || p < 0 || p > 1)) return;
  const section = element('section', null, panel);
  section.setAttribute('aria-label', 'Dự báo cách biệt bàn thắng');
  element('h3', 'Cách biệt bàn thắng sau 90 phút', section, 'owner-section-label');
  const grid = element('div', null, section, 'owner-scoreline-grid');
  for (const [label, chance] of margins) {
    const card = element('div', null, grid, 'owner-scoreline-card');
    element('span', (chance * 100).toFixed(1) + '%', card);
    element('small', label, card);
  }
};
