'use strict';

const BACAZO_ODDS_API_NOTICES = {
  exhausted: 'The Odds API đã hết lượt.',
  insufficient: 'The Odds API còn 1 lượt, chưa đủ để tải dữ liệu cho một giải.',
  key_required: 'The Odds API cần khóa hợp lệ.'
};

window.bacazoPoissonForecast = (panel, fixture, result, element, apiStatus) => {
  const heading = element('h2', 'Dự báo tỷ số thứ hai', panel);
  heading.id = 'poisson-forecast-heading';
  panel.setAttribute('aria-labelledby', heading.id);
  element('p', 'Poisson–Shin từ dữ liệu trước trận', panel, 'poisson-forecast-meta');

  const message = BACAZO_ODDS_API_NOTICES[apiStatus?.state];
  if (message) {
    const notice = element('p', message, panel, 'poisson-forecast-notice');
    notice.setAttribute('role', 'status');
    const action = element('a', 'Đổi khóa API trên GitHub', notice);
    action.href = 'https://github.com/thienvan99/bacazo/settings/secrets/actions';
  }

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
