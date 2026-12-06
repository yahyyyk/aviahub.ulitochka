"""Check that engineering evidence follows the actual selected setup."""

import json
from html import unescape
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'app'))

import main


class EngineeringAccessTests(unittest.TestCase):
    @unittest.skipUnless('npk-after' in main.DEMO_NAMES, 'Для проверки нужен выданный комплект NP-K')
    def test_controlled_counterbore_keeps_engineering_evidence_after_change(self):
        cases = (('npk-before', 'M01', 'ready', '320 × 240 × 260'),
                 ('npk-after', 'M02', 'review', '290 × 210 × 245'))
        with TemporaryDirectory() as name:
            for case, station, status, capacity in cases:
                with self.subTest(case=case):
                    run = main.scenario(case, Path(name))
                    result = json.loads((run / 'documentation.json').read_text(encoding='utf-8'))
                    op = next(card for card in result['cards'] if card['code'] == 'OP70')
                    self.assertEqual((op['machine'], op['status']), (station, status))
                    proof = result['engineering_access'][op['key']]
                    self.assertIn('поверхностью A к инструменту', proof['setup'])
                    rows = '\n'.join(f'{row["source"]} {row["detail"]}' for row in proof['checks'])
                    for fragment in ('#1541', '112 × 78 × 20', capacity, 'A05_03 · P70A', 'T02 + AH01 + FX02',
                                     'RES_CB', 'Диаметр фрезы 8 < 16', 'Рабочая длина 23 ≥ глубины 3',
                                     '0,0283 мм', 'RQ-31', 'INS-03'):
                        self.assertIn(fragment, rows)
                    self.assertIn('фактический вылет', proof['question'])
                    html = unescape((run / 'report.html').read_text(encoding='utf-8'))
                    self.assertIn('Доступ к поверхности и проверка установа', html)
                    self.assertIn(f'паспортную зону {capacity} мм', html)
