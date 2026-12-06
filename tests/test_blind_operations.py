"""Verify opt-in blind-hole setup selection and rejection paths."""

from copy import deepcopy
from pathlib import Path
import unittest

from test_blind_holes import FIXTURE, requirement

from blind_operations import CATALOG_FILE, training_catalogs
import geometry
import inputs
from planning import analyze, validate_machine


PROJECT = Path(__file__).resolve().parents[1]
JOB = {'material': 'EN AW-6082 T6', 'stock_mm': [94, 68, 20], 'finished_mm': [90, 64, 18]}


class TrainingBlindOperations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        common = PROJECT / 'data/common'
        cls.standard = {name: inputs.csv_rows(inputs.choose(common, f'*{code}*.csv'), code)
                        for name, code in inputs.CATALOG.items()}
        cls.training = training_catalogs(cls.standard, PROJECT / CATALOG_FILE)
        cls.holes = geometry.analyze(FIXTURE, [
            requirement('L01', 1, (15, 20, 0), 'Диаметр', 6),
            requirement('S01', 1, (0, 36, 5), 'Диаметр', 5),
            requirement('D01', 1, (4, 48, 14), 'Диаметр', 4, 'Наклонное глухое отверстие'),
        ])

    def get_route(self, catalogs, holes=None, job=None, availability=(), risks=None):
        route, transitions = analyze(job or JOB, holes or self.holes, {'risks': risks or {}},
                                     catalogs, availability, {'rules': []})
        return route['operations'], transitions['operations']

    def test_correct_split_and_default_block(self):
        default, _ = self.get_route(self.standard)
        self.assertEqual(default[0]['key'], 'blind-holes')
        self.assertEqual(default[0]['status'], 'blocked')
        operations, details = self.get_route(self.training)
        chosen = [op for op in operations if op['code'].startswith('TR-')]
        self.assertEqual([op['code'] for op in chosen], ['TR-71', 'TR-72', 'TR-73'])
        self.assertEqual([op['elements'] for op in chosen], [['L01'], ['S01'], ['D01']])
        self.assertTrue(all(op['status'] == 'ready' for op in operations))
        self.assertEqual(operations[-1]['machine'], 'Q01')
        self.assertEqual([details[op['key']]['transitions'][0]['fixture'] for op in chosen],
                         ['TR-F01', 'TR-F02', 'TR-F03'])

    def test_geometry_and_capability_rejection(self):
        changes = [
            ('фреза не помещается', 'resources', 'resource_id', 'TR-T03', 'diameter_mm', '7'),
            ('короткая фреза', 'resources', 'resource_id', 'TR-T03', 'work_length_mm', '3'),
            ('режим для другого материала', 'modes', 'cutting_resource_id', 'TR-R03', 'material', 'Другая заготовка'),
        ]
        for description, table, selector, ident, field, value in changes:
            with self.subTest(case=description):
                catalogs = deepcopy(self.training)
                next(row for row in catalogs[table] if row[selector] == ident)[field] = value
                operations, _ = self.get_route(catalogs)
                self.assertEqual((operations[0]['status'], operations[-1]['status']), ('blocked', 'waiting'))

        altered = deepcopy(self.holes)
        altered['elements']['S01']['axis'] = [0, 1, 0]
        operations, _ = self.get_route(self.training, holes=altered)
        side = next(op for op in operations if op['code'] == 'TR-72')
        self.assertEqual(side['status'], 'blocked')
        self.assertIn('направление оси', side['reason'])

    def test_unavailable_stations(self):
        changes = [{'machine_id': ident, 'available': 'no'} for ident in ('M01', 'M02')]
        operations, _ = self.get_route(self.training, availability=changes)
        self.assertEqual(operations[0]['status'], 'blocked')
        self.assertIn('исключён по A10_03', operations[0]['reason'])

    def test_selects_alternative_when_latest_measurement_confirms_stop(self):
        for state, age in (('FAILURE', 1 / 60), ('PLANNED_MAINT', 3), ('OTHER_STOP', 1)):
            with self.subTest(state=state, age=age):
                risks = {'M01': {'risk': 0.01, 'active_failure': False, 'age_hours': age,
                                 'observation': {'state': state}}}
                operations, _ = self.get_route(self.training, risks=risks)
                self.assertEqual(operations[0]['machine'], 'M02')
                self.assertIn(state, operations[0]['rejections']['M01'])
                risks['M01']['age_hours'] = 3.01
                operations, _ = self.get_route(self.training, risks=risks)
                self.assertNotIn('M01', operations[0]['rejections'])

    def test_milling_capability_does_not_depend_on_constraint_wording(self):
        machine = next(row for row in self.standard['machines'] if row['machine_id'] == 'M03')
        machine = {**machine, 'operation_ids': 'OP30', 'constraints': 'Круговая интерполяция XY недоступна'}
        operation = {'operation_id': 'OP30', 'machine_ids': 'M03'}
        self.assertIn('интерполяция XY', validate_machine(machine, operation, JOB, [], JOB['finished_mm'], {}))
        machine['capabilities'] = 'milling|xy_interpolation|3axis'
        self.assertEqual(validate_machine(machine, operation, JOB, [], JOB['finished_mm'], {}), '')


if __name__ == '__main__':
    unittest.main()
