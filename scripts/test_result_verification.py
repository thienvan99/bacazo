from datetime import datetime, timezone
import sys
import unittest

from export import RUNTIME

sys.path[:0] = [str(RUNTIME), str(RUNTIME / 'QA_DOI_CHIEU_24NOV')]
import qa_24z as qa
from XAC_MINH_KET_QUA_23Z import TWO_SOURCES, resolve


class ResultVerificationTest(unittest.TestCase):
    def setUp(self):
        self.forecast = {
            'fixture_id': 'swiss-test', 'league_code': 'ch.1', 'season': '2026-27',
            'home': 'Thun', 'away': 'St. Gallen', 'kickoff_utc': '2026-11-29T15:30:00Z',
            'computed_utc': '2026-11-29T09:00:00Z',
        }
        self.event = {
            'idEvent': '2493413', 'idLeague': '4675', 'strSeason': '2026-2027', 'strSport': 'Soccer',
            'strHomeTeam': 'Thun', 'strAwayTeam': 'St. Gallen', 'strStatus': 'FT',
            'strTimestamp': '2026-11-29T15:30:00', 'dateEvent': '2026-11-29', 'strTime': '15:30:00',
            'intHomeScore': '2', 'intAwayScore': '0',
        }
        self.row = {'date': '2026-11-29', 'home': 'Thun', 'away': 'St. Gallen',
                    'source_score': [2, 0], 'source_ref': {'row_index': 91}}
        self.now = datetime(2026, 11, 29, 19, tzinfo=timezone.utc)

    def resolve(self, events, rows):
        def fetch(url):
            self.assertTrue(url.endswith('eventsday.php?d=2026-11-29&l=4675'))
            return {'events': events}

        return resolve([self.forecast], qa, {'ch.1': 'sui.1'}, fetch=fetch, at=self.now,
                       swiss_results=lambda: ('https://example.com/results.csv', rows))

    def test_swiss_result_needs_two_agreeing_sources(self):
        results, errors = self.resolve([self.event], [self.row])
        self.assertEqual(errors, [])
        result = results['swiss-test']
        self.assertEqual(result['verification'], TWO_SOURCES)
        self.assertEqual(result['score90'], [2, 0])
        self.assertEqual([ref['name'] for ref in result['source_refs']], ['TheSportsDB', 'OpenMatchday'])

        for rows in ([], [dict(self.row, date='2026-11-30')], [dict(self.row, source_score=[1, 0])],
                     [self.row, self.row]):
            with self.subTest(rows=rows):
                self.assertEqual(self.resolve([self.event], rows)[0], {})

    def test_swiss_requires_a_unique_final_after_a_valid_prematch_forecast(self):
        for events in ([dict(self.event, strStatus='In Progress')],
                       [dict(self.event, strSeason='2025-2026')],
                       [dict(self.event, intHomeScoreExtra='1')], [self.event, self.event]):
            with self.subTest(events=events):
                self.assertEqual(self.resolve(events, [self.row])[0], {})
        self.forecast['computed_utc'] = self.forecast['kickoff_utc']
        self.assertEqual(self.resolve([self.event], [self.row])[0], {})

    def test_team_aliases_are_league_scoped(self):
        self.assertTrue(qa.name_ok('Ajax Amsterdam', 'Ajax', 'nl.1'))
        self.assertFalse(qa.name_ok('Ajax Amsterdam', 'Ajax', 'fr'))
        self.assertFalse(qa.name_ok('Ajax Reserves', 'Ajax', 'nl.1'))
