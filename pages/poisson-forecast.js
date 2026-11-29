'use strict';

window.bacazoPoissonForecast = (panel, fixture, result, element) => {
  const heading = element('h2', 'Dự báo tỷ số thứ hai', panel);
  heading.id = 'poisson-forecast-heading';
  panel.setAttribute('aria-labelledby', heading.id);
  element('p', 'Poisson độc lập từ lịch sử bàn thắng', panel, 'poisson-forecast-meta');

  if (!fixture) {
    element('p', 'Chọn một trận để xem dự báo.', panel, 'muted');
    return;
  }
  element('p', fixture.home + ' – ' + fixture.away, panel, 'poisson-forecast-match');

  if (!result || !Array.isArray(result.top3) || result.top3.length !== 3 || !(Date.parse(result.kickoff_utc) > Date.now())) {
    element('p', 'Chưa có bản lưu DựBáo2 trước giờ đá.', panel, 'muted');
    return;
  }

  const scores = element('dl', null, panel, 'poisson-forecast-scores');
  for (const [i, [home, away]] of result.top3.entries()) {
    const row = element('div', null, scores);
    element('dt', 'Tỷ số ' + (i + 1), row);
    element('dd', home + ' – ' + away, row);
  }
};
