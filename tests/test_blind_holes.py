"""Verify three drilling directions on a single STEP body."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from geometry import analyze


FIXTURE = Path(__file__).with_name('fixtures') / 'mixed_blind_holes.step'


def requirement(hole, number, entry, parameter, nominal, kind='Глухое отверстие'):
    x, y, z = entry
    return {'requirement_id': f'{hole}-{number}', 'part_id': 'MIXED',
            'element_id': hole, 'feature_type': kind, 'locator': '',
            'x_mm': str(x), 'y_mm': str(y), 'z_mm': str(z), 'parameter': parameter,
            'nominal_or_limit': str(nominal), 'lower_deviation': '-0.1',
            'upper_deviation': '0.1', 'unit': 'mm', 'reference_bases': '',
            'measurement_id': 'INS-03', 'note': ''}


class MixedBlindHoles(unittest.TestCase):
    def setUp(self):
        self.bottom = (15, 20, 0)
        self.side = (0, 36, 5)
        self.inclined = (4, 48, 14)
        self.requirements = [
            requirement('B01', 1, self.bottom, 'Диаметр', 6),
            requirement('B01', 2, self.bottom, 'Глубина_от_A', 4),
            requirement('S01', 1, self.side, 'Диаметр', 5),
            requirement('S01', 2, self.side, 'Глубина_от_B', 8),
            requirement('D01', 1, self.inclined, 'Диаметр', 4, 'Наклонное глухое отверстие'),
            requirement('D01', 2, self.inclined, 'Глубина_вдоль_оси', 6),
            requirement('D01', 3, self.inclined, 'Угол_к_Z', '45.00'),
        ]

    def test_mixed_directions_match_one_step(self):
        geometry = analyze(FIXTURE, self.requirements)
        self.assertEqual(geometry['dimensions_mm'], [90, 64, 18])
        self.assertEqual(geometry['questions'], [])
        for key, side, entry, depth, axis in [
            ('B01', 'bottom', self.bottom, 4, (0, 0, 1)),
            ('S01', 'side', self.side, 8, (1, 0, 0)),
            ('D01', 'inclined', self.inclined, 6, (2**-0.5, 0, -2**-0.5)),
        ]:
            with self.subTest(key=key):
                item = geometry['elements'][key]
                self.assertEqual((item['kind'], item['status'], item['side']), ('blind_hole', 'matched', side))
                self.assertEqual(item['entry_mm'], list(entry))
                self.assertAlmostEqual(item['depth'], depth)
                for actual, expected in zip(item['axis'], axis):
                    self.assertAlmostEqual(actual, expected)

    def test_nominal_depth_or_angle_cannot_override_step(self):
        for index, incorrect in [(1, '4.5'), (6, '46.00')]:
            with self.subTest(index=index):
                rows = [dict(row) for row in self.requirements]
                rows[index]['nominal_or_limit'] = incorrect
                geometry = analyze(FIXTURE, rows)
                self.assertEqual(geometry['elements'][rows[index]['element_id']]['status'], 'unmatched')
                self.assertTrue(any(item['status'] == 'uncovered' for item in geometry['elements'].values()))

    def test_incomplete_entry_is_not_used_to_disambiguate(self):
        rows = [dict(row, z_mm='') if row['element_id'] == 'S01' else row for row in self.requirements]
        geometry = analyze(FIXTURE, rows)
        self.assertEqual(geometry['elements']['S01']['status'], 'unmatched')


if __name__ == '__main__':
    unittest.main()
