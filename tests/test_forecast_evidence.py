"""Check that published forecast evidence distinguishes events from overlapping windows."""

import csv
from datetime import datetime, timedelta
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'app'))

import forecast
import inputs


ML = PROJECT / 'data/common/04_Данные_ML'
HISTORY = ML / '!A08_История_показаний.csv'
EVENTS = ML / '!A09_Журнал_событий.csv'
TRAINING_MOMENT = datetime.fromisoformat('2026-11-28T09:00:00+03:00')
CONTROL_READINGS = PROJECT / 'data/parts/NP-K/04_Данные_ML/!A10_01_Показания_на_защите.csv'


class ForecastEvidenceTests(unittest.TestCase):
    def assert_forecast(self, moment, readings, windows, brier, baseline_brier):
        result = forecast.analyze(HISTORY, EVENTS, moment, later_path=readings)
        validation = result['validation']
        self.assertEqual(validation['train_count'], 1107)
        self.assertEqual(validation['train_positive'], 168)
        self.assertEqual(validation['train_failure_events'], 21)
        self.assertEqual(validation['test_count'], windows)
        self.assertEqual(validation['test_positive'], 32)
        self.assertEqual(validation['test_failure_events'], 4)
        self.assertAlmostEqual(validation['baseline_probability'], 168 / 1107)
        self.assertAlmostEqual(validation['model']['brier'], brier)
        self.assertAlmostEqual(validation['baseline']['brier'], baseline_brier)
        self.assertTrue(any('15,18%' in line and '168 из 1107' in line for line in result['notes']))

    def test_training_case_reports_events_and_unchanged_scores(self):
        self.assert_forecast(TRAINING_MOMENT, None, 195, 0.008670740384409115, 0.13732521398593184)

    @unittest.skipUnless(CONTROL_READINGS.is_file(), 'Для проверки нужен выданный A10_01')
    def test_control_case_reports_events_and_unchanged_scores(self):
        moment = datetime.fromisoformat('2026-12-06T09:00:00+03:00')
        self.assert_forecast(moment, CONTROL_READINGS, 231, 0.007334154857947831, 0.11951321568612865)

    @unittest.skipUnless(CONTROL_READINGS.is_file(), 'Для проверки нужен выданный A10_01')
    def test_bundled_readings_require_an_exact_uploaded_part(self):
        parts, common = PROJECT / 'data/parts', PROJECT / 'data/common'
        bundle = inputs.locate(parts / 'NP-K', common)
        with TemporaryDirectory() as name:
            folder = Path(name)
            upload = {'A10_01': None}
            for key in ('STEP', 'A02', 'A03'):
                upload[key] = folder / f'{key}{bundle[key].suffix}'
                upload[key].write_bytes(bundle[key].read_bytes())
            self.assertEqual(inputs.bundled_readings(upload, parts, common), CONTROL_READINGS)

            explicit = folder / 'readings.csv'
            explicit.write_bytes(b'User readings')
            self.assertEqual(inputs.bundled_readings({**upload, 'A10_01': explicit}, parts, common), explicit)
            for key in ('STEP', 'A02', 'A03'):
                with self.subTest(changed=key):
                    original = upload[key].read_bytes()
                    upload[key].write_bytes(original + b'\n')
                    self.assertIsNone(inputs.bundled_readings(upload, parts, common))
                    upload[key].write_bytes(original)

    def test_duplicate_and_future_events_leave_evidence_unchanged(self):
        rows = forecast.rows(EVENTS)
        duplicate = next(row for row in rows if row['event_id'] == 'E032')
        future = {**duplicate, 'event_id': 'FUTURE',
                  'started_at': (TRAINING_MOMENT + timedelta(hours=1)).isoformat(), 'ended_at': ''}
        expected = forecast.analyze(HISTORY, EVENTS, TRAINING_MOMENT)
        with TemporaryDirectory() as name:
            journal = Path(name) / 'journal.csv'
            with journal.open('w', encoding='utf-8-sig', newline='') as file:
                writer = csv.DictWriter(file, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows([*rows, duplicate, future])
            self.assertEqual(forecast.analyze(HISTORY, journal, TRAINING_MOMENT), expected)
