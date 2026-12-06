"""Verify that the digital thread links to a specific operation in the route."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from digital_thread import build, render
from views import route_panel


class ReportLinksTests(unittest.TestCase):
    def test_repeated_operation_code_has_distinct_targets(self):
        cards = [
            {'number': number, 'code': 'OP15', 'name': 'Межоперационное перемещение',
             'machine': 'M01', 'workplace': 'Участок обработки', 'status': 'ready',
             'status_text': 'Назначено', 'reason': '', 'elements': ['H01']}
            for number in ('050', '090')
        ]
        result = {'cards': cards}
        geometry = {'elements': {'H01': {'status': 'matched', 'step_ids': [42]}}}
        result['digital_thread'] = build(result, geometry)

        route = route_panel(cards)
        thread = render(result)
        for number in ('050', '090'):
            anchor = f'operation-{number}-OP15'
            self.assertEqual(route.count(f'id="{anchor}"'), 1)
            self.assertIn(f'href="#{anchor}">{number} / OP15</a>', thread)
