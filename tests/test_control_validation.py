"""Exercise final inspection through the normal route calculation."""

import csv
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'app'))

import main


def control(result):
    return next(card for card in result['cards'] if card['code'] == 'OP80')


def modify_csv(source, destination, id_column, selected, **changes):
    with source.open(encoding='utf-8-sig', newline='') as file:
        reader = csv.DictReader(file)
        columns, rows = reader.fieldnames, list(reader)
    for row in rows:
        if row[id_column] == selected:
            row.update(changes)
    with destination.open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


class ControlValidationTests(unittest.TestCase):
    @unittest.skipUnless('npk-after' in main.DEMO_NAMES, 'Для проверки нужен выданный комплект NP-K')
    def test_control_plan_waits_for_official_risk_decisions(self):
        with TemporaryDirectory() as name:
            folder = Path(name)
            main.scenario('npk-before', folder)
            result_path = main.scenario('npk-after', folder)
            result = json.loads((result_path / 'documentation.json').read_text(encoding='utf-8'))
            inspection = control(result)
            reviews = ['OP10', 'OP20', 'OP25', 'OP30', 'OP70']
            self.assertEqual([card['code'] for card in result['cards'] if card['status'] == 'review'], reviews)
            self.assertEqual(len(result['diff']['changes']), 8)
            self.assertEqual(inspection['control_prerequisites'], reviews)
            self.assertEqual(inspection['control_status_text'], 'Ожидает решения технолога')
            self.assertEqual(inspection['machine'], 'Q01')
            self.assertEqual([step['code'] for step in inspection['transitions']], ['P80A', 'P80B'])
            rows = {row['id']: row for row in inspection['controls']}
            self.assertEqual(len(inspection['controls']), 33)
            self.assertEqual(set(rows), {f'RQ-{number:02d}' for number in range(1, 34)})
            self.assertEqual(rows['RQ-25']['criterion'], '10,000–10,015 мм')
            self.assertIn('≤ 0,1 мм', rows['RQ-31']['criterion'])

    def test_bad_criteria_and_instruments_require_review(self):
        cases = (
            ('A02', 'requirement_id', 'RQ-25', {'lower_deviation': '0.019'}, 'Нижнее отклонение'),
            ('A02', 'requirement_id', 'RQ-25', {'lower_deviation': 'invalid'}, 'конечными числами'),
            ('A02', 'requirement_id', 'RQ-25', {'upper_deviation': 'NaN'}, 'конечными числами'),
            ('A02', 'requirement_id', 'RQ-25', {'upper_deviation': '2.1'}, 'выходят за диапазон INS-04'),
            ('A02', 'requirement_id', 'RQ-25', {'measurement_id': 'FX04'}, 'не является средством контроля'),
            ('A05_02', 'operation_id', 'OP80', {'measurement_ids': 'INS-01|INS-02|INS-03|INS-05'}, 'A05_02'),
        )
        for source, id_column, selected, changes, note in cases:
            with self.subTest(changes=changes), TemporaryDirectory() as name:
                folder = Path(name)
                files = main.inputs.locate(main.PARTS / 'NP-01', main.COMMON)
                edited = folder / 'edited.csv'
                modify_csv(files[source], edited, id_column, selected, **changes)
                result = main.run({**files, source: edited}, folder / 'result')
                inspection = control(result)
                self.assertEqual(inspection['status'], 'review')
                row = next(row for row in inspection['controls'] if row['id'] == 'RQ-25')
                self.assertIn(note, row['note'])

    def test_missing_control_transitions_stop_the_operation(self):
        files = main.inputs.locate(main.PARTS / 'NP-01', main.COMMON)
        for ids, reason in (('P80A', 'записи заключения'), ('P80A|P80Z', 'В A05_03 нет перехода P80Z')):
            with self.subTest(ids=ids), TemporaryDirectory() as name:
                folder = Path(name)
                edited = folder / 'operations.csv'
                modify_csv(files['A05_02'], edited, 'operation_id', 'OP80', transition_ids=ids)
                inspection = control(main.run({**files, 'A05_02': edited}, folder / 'result'))
                self.assertEqual(inspection['status'], 'blocked')
                self.assertIsNone(inspection['machine'])
                self.assertIn(reason, inspection['reason'])

    @unittest.skipUnless('npk-before' in main.DEMO_NAMES, 'Для проверки нужен выданный комплект NP-K')
    def test_missing_h01s_location_limit_preserves_control_plan(self):
        with TemporaryDirectory() as name:
            folder = Path(name)
            files = main.inputs.locate(main.PARTS / 'NP-K', main.COMMON)
            edited = folder / 'requirements.csv'
            modify_csv(files['A02'], edited, 'requirement_id', 'RQ-31', nominal_or_limit='')
            result = main.run({**files, 'A02': edited}, folder / 'result')
            inspection = control(result)
            self.assertEqual(inspection['status'], 'waiting')
            self.assertIsNone(inspection['machine'])
            self.assertNotIn('Выбрано указанное', inspection['reason'])
            self.assertIn('OP70', inspection['reason'])
            row = next(row for row in inspection['controls'] if row['id'] == 'RQ-31')
            self.assertIn('отсутствует номинал или предел', row['note'])
