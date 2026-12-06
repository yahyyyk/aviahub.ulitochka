"""Verify the assembled records and provide a bounded view for external review."""

import math
import re

from report_data import control_card, step_card

ACTIVE = {'ready', 'review'}
INACTIVE = {'blocked', 'waiting'}
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,40}')
PERCENT = re.compile(r'\d{1,3}(?:[.,]\d{1,6})?%')


def _id(value):
    return value if isinstance(value, str) and ID.fullmatch(value) else None


def _ids(values, limit=30):
    return [ident for value in values[:limit] if (ident := _id(value)) is not None]


def _risk_percent(value):
    if not isinstance(value, str) or not PERCENT.fullmatch(value):
        return None
    percent = float(value[:-1].replace(',', '.'))
    return percent if percent <= 100 else None


def _risk_map(result):
    return {row['machine']: _risk_percent(row['risk_text']) for row in result['forecast_view']['rows']}


def _out_of_range(mode):
    for field in ('n_rpm', 'feed_mm_min', 'ap_mm'):
        selected = mode[field]
        limits = mode[f'{field}_range']
        if selected is None and limits is None:
            continue
        if (not isinstance(limits, (list, tuple)) or len(limits) != 2
                or not all(type(value) in (int, float) and math.isfinite(value) for value in (selected, *limits))
                or not limits[0] <= selected <= limits[1]):
            return True
    return False


def check_result(result, route, transitions, *, requirements=None):
    """Check cross-artifact consistency, including valid routes ending in a stop."""
    issues = []

    def report(code, message):
        if len(issues) < 30:
            issues.append({'code': code, 'message': message})

    cards = result['cards']
    operations = route['operations']
    details = transitions['operations']
    keys = [operation['key'] for operation in operations]
    numbers = [operation['number'] for operation in operations]
    if not keys or len(set(keys)) != len(keys) or len(set(numbers)) != len(numbers):
        report('ROUTE_NUMBERING', 'В маршруте нет операций либо повторяются ключи или номера.')
    if keys != [card['key'] for card in cards] or set(keys) != set(details):
        report('OPERATION_COVERAGE', 'Ключи и порядок операций в маршруте и картах либо состав переходов расходятся.')
        return issues
    if not any(op['code'] == 'OP80' for op in operations):
        report('CONTROL_CARD_MISSING', 'В комплекте отсутствует операция технического контроля OP80.')
    if result['stop'] != route['stop'] or bool(route['stop']) != any(op['status'] == 'blocked' for op in operations):
        report('STOP_STATUS', 'Состояние остановки в маршруте и отчёте расходится.')

    excluded = {item['machine_id'] for item in result['availability'] if item['available'] == 'no'}
    risks = _risk_map(result)
    stopped = False
    for operation, card in zip(operations, cards):
        key = operation['key']
        number = operation['number']
        machine = operation['machine']
        status = operation['status']
        detail = details[key]
        if any(card[field] != operation[field] for field in ('number', 'code', 'machine', 'status', 'elements', 'transfer')):
            report('CARD_ROUTE_MISMATCH', f'Операция {number}: станок, статус или связь с элементом в карте расходятся с маршрутом.')
        if status not in ACTIVE | INACTIVE or (stopped and status != 'waiting') or (not stopped and status == 'waiting'):
            report('OPERATION_STATUS', f'Операция {number}: статус не согласован с последовательностью остановки.')
        stopped = stopped or status == 'blocked'
        if status in ACTIVE:
            if not machine or machine in excluded or machine in operation['rejections'] or machine not in operation['candidates']:
                report('MACHINE_NOT_ALLOWED', f'Операция {number}: назначение станка не подтверждено доступностью и списком допущенных кандидатов.')
            elif any(risks.get(other) is not None and
                     (risks.get(machine) is None or risks[other] < risks[machine])
                     for other in operation['candidates'] if other != machine):
                report('MACHINE_RISK_ORDER', f'Операция {number}: у другого допустимого кандидата ниже показанный риск.')
            if not detail['transitions']:
                report('TRANSITIONS_MISSING', f'Операция {number}: для назначенного станка нет переходов.')
        elif machine or detail['transitions']:
            report('STOPPED_ASSIGNMENT', f'Операция {number}: после остановки осталось назначение станка или переходы.')

        for step in detail['transitions']:
            if step['mode'] and _out_of_range(step['mode']):
                report('CUTTING_MODE_RANGE', f'Операция {number}: значение режима выходит за указанный диапазон перехода.')
        # Compare exported fields without rebuilding the explanation of what to measure.
        rendered_steps = [step_card(step, '') for step in detail['transitions']]
        visible = ('code', 'action', 'tooling', 'mode')
        expected = [tuple(step[k] for k in visible) for step in rendered_steps]
        actual = [tuple(step[k] for k in visible) for step in card['transitions']]
        if card['setup'] != detail['setup'] or expected != actual:
            report('TRANSITION_CARD_MISMATCH', f'Операция {number}: установ, инструмент или режим в карте расходятся с переходами.')
        if [control_card(row) for row in detail['controls']] != card['controls']:
            report('CONTROL_CARD_MISMATCH', f'Операция {number}: карта технического контроля потеряла или изменила требования.')
        if operation['code'] == 'OP80':
            requirement_ids = [row['id'] for row in detail['controls']]
            if not requirement_ids or len(set(requirement_ids)) != len(requirement_ids):
                report('CONTROL_COVERAGE', f'Операция {number}: в плане контроля нет требований или повторяются их ID.')
            if requirements is not None:
                expected_rows = {row['requirement_id']: row for row in requirements}
                actual_rows = {row['id']: row['requirement'] for row in detail['controls']}
                if expected_rows != actual_rows:
                    report('CONTROL_INPUT_MISMATCH', f'Операция {number}: состав или значения требований отличаются от A02.')
    return issues


def _dimensions(values):
    return [value if type(value) in (int, float) and math.isfinite(value) else None for value in values[:3]]


def review_payload(result, issues):
    """Send only structured run facts, omitting filenames, notes and source text."""
    cards = result['cards']
    job = result['job']
    risks = _risk_map(result)
    holes = result.get('blind_holes', [])
    geometry_evidence = [
        {'id': _id(hole['id']), 'step_faces': [face for face in hole['step_faces'][:12] if type(face) is int],
         'entry_mm': _dimensions(hole['entry_mm']), 'axis': _dimensions(hole['axis']),
         'diameter_mm': hole['diameter_mm'], 'depth_mm': hole['depth_mm'], 'side': hole['side']}
        for hole in holes[:24]
    ]
    return {
        **({'blind_hole_count': len(holes), 'blind_holes': geometry_evidence} if holes else {}),
        'geometry_mm': _dimensions(result['dimensions']),
        'declared_dimensions_mm': _dimensions(job['finished_mm']),
        'stock_mm': _dimensions(job['stock_mm']),
        'has_route_stop': bool(result['stop']),
        'requires_engineer_review': bool(result['questions']),
        'operation_count': len(cards),
        'operations': [
            {
                'id': _id(op['key']),
                'number': _id(op['number']),
                'status': op['status'] if op['status'] in ACTIVE | INACTIVE else None,
                'machine': _id(op['machine']),
                'candidates': _ids(op['candidates']),
                'target_count': len(op['elements']),
                'transition_count': len(op['transitions']),
                'control_count': len(op['controls']),
            }
            for op in cards[:40]
        ],
        'unavailable': _ids([row['machine_id'] for row in result['availability'] if row['available'] == 'no']),
        'risk_percent': {ident: percent for machine, percent in list(risks.items())[:30] if (ident := _id(machine))},
        'local_issues': [
            {'code': issue['code'], **({'source': issue['source']} if issue.get('source') in {'A02', 'A03'} else {})}
            for issue in issues[:30]
        ],
    }
