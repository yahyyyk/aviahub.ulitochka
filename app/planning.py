"""Route construction and transition validation using the workshop catalogs."""

from decimal import Decimal, DecimalException
from math import hypot
import re

from blind_operations import machine_capabilities, validate_cutter, validate_setup
from forecast import OBSERVATION_FRESHNESS_HOURS

HIGH = 0.5
MILLING_OPERATIONS = {'OP10', 'OP20', 'OP25', 'OP30', 'OP70'}
STOPPED_STATES = {'FAILURE', 'OTHER_STOP', 'PLANNED_MAINT'}
UNCONFIRMED_BLIND_HOLES = 'blind-holes'
SETUPS = {
    'OP10': 'Установ 1: подкладки FX01, вывести A. Установ 2: опереться на обработанную A и вывести противоположную плоскость.',
    'OP20': 'Опора на A, ориентация по заготовке. Обработать B и C, проверить свободный доступ к внешнему контуру.',
    'OP25': 'Опора A, упоры B/C. Доступ сверху и со стороны Xmax.',
    'OP30': 'Опора A, упоры B/C, карман открыт вверх. Прижимы вне контура кармана.',
    'OP40': 'Опора A, упоры B/C. Ось инструмента параллельна Z, обеспечить свободный выход сверла.',
    'OP50': 'Опора A, упоры B/C. Ось инструмента параллельна Z, обеспечить свободный выход сверла.',
    'OP60': 'Опора A, упоры B/C. Перепроверить положение оси после переустановки, обеспечить выход развёртки.',
    'OP70': 'Перевернуть заготовку поверхностью A к инструменту. Опоры по верхней плоскости вне кармана и уступа, упоры по B/C. Перепроверить номинальную общую ось со сквозным отверстием.',
    'OP75': 'Доступ к обработанным кромкам. Установ в FX01, проверить зажим и выступание детали.',
    'OP80': 'Контрольный стол FX04. Ориентировать по A/B/C, обеспечить доступ щупа к каждой стороне.',
}
KINDS = {'datum': 'OP10', 'envelope': 'OP20', 'ledge': 'OP25', 'pocket': 'OP30', 'counterbore': 'OP70'}
DIAMETER_RANGE = re.compile(r'(\d+(?:[.,]\d+)?)\s*(?:…|\.\.\.|–)\s*(\d+(?:[.,]\d+)?)\s*мм\b', re.I)
MEASUREMENT_CATEGORIES = {'средство измерений', 'средство осмотра'}


def keys(field):
    return [value for value in field.split('|') if value]


def index(rows, code):
    return {row[code]: row for row in rows}


def targets_by_op(geometry, tool_diameter, reamer_diameter):
    targets = {code: [] for code in ('OP10', 'OP20', 'OP25', 'OP30', 'OP40', 'OP50', 'OP60', 'OP70', 'OP75', 'OP80')}
    for element, feature in geometry['elements'].items():
        rows = feature['requirements']
        if feature['status'] == 'uncovered':
            kind = feature['kind']
            if kind == 'hole' and abs(feature['diameter'] - reamer_diameter) < .001:
                targets['OP50'].append(element)
                targets['OP60'].append(element)
            elif kind == 'hole':
                targets['OP40'].append(element)
            elif kind in KINDS:
                targets[KINDS[kind]].append(element)
        elif feature['status'] != 'matched':
            kind = rows[0]['feature_type'].casefold()
            code = {'базовая поверхность': 'OP10', 'габарит': 'OP20', 'продольный уступ': 'OP25', 'глухой карман': 'OP30',
                    'цилиндрическая ступень': 'OP70', 'сквозное отверстие': 'OP40'}.get(kind, 'OP80')
            if code != 'OP80':
                targets[code].append(element)
        elif feature['kind'] == 'hole':
            if abs(feature['diameter'] - tool_diameter) < .001:
                targets['OP40'].append(element)
            elif abs(feature['diameter'] - reamer_diameter) < .001:
                targets['OP50'].append(element)
                targets['OP60'].append(element)
            else:
                targets['OP40'].append(element)
        elif feature['kind'] != 'blind_hole':
            if feature['kind'] == 'datum' and element in {'B', 'C'}:
                targets['OP20'].append(element)
            elif feature['kind'] == 'envelope':
                targets['OP10'].append(element)
                targets['OP20'].append(element)
            else:
                targets[KINDS[feature['kind']]].append(element)
        targets['OP80'].append(element)
    return targets


def numeric_range(row, low, high, cap=None):
    if not row[low] and not row[high]:
        return None
    a, b = float(row[low]), float(row[high])
    b = min(b, float(cap)) if cap else b
    if a > b:
        raise ValueError(f'нет пересечения паспортного и справочного диапазонов для {low}')
    return [a, b]


def control_numbers(row):
    value = row['nominal_or_limit']
    if not value:
        raise ValueError('В A02 отсутствует номинал или предел')
    if row['parameter'].casefold() == 'обозначение базы':
        return value, None, None
    try:
        number = Decimal(value)
        if not number.is_finite():
            raise ValueError('Номинал и пределы A02 должны быть конечными числами')
        if row['parameter'].casefold().endswith('макс'):
            return number, None, None
        if not all((row['lower_deviation'], row['upper_deviation'])):
            raise ValueError('В A02 нужны оба предельных отклонения')
        low, high = map(Decimal, (row['lower_deviation'], row['upper_deviation']))
        if not low.is_finite() or not high.is_finite():
            raise ValueError('Номинал и пределы A02 должны быть конечными числами')
        if low > high:
            raise ValueError('Нижнее отклонение A02 больше верхнего')
        if not (number + low).is_finite() or not (number + high).is_finite():
            raise ValueError('Номинал и пределы A02 должны быть конечными числами')
    except DecimalException as error:
        raise ValueError('Номинал и пределы A02 должны быть конечными числами') from error
    return number, low, high


def validate_machine(machine, operation, job, elements, expected_size, availability):
    ident, code = machine['machine_id'], operation['operation_id']
    if availability.get(ident, machine['available']) != 'yes':
        return 'исключён по A10_03' if ident in availability else 'недоступен по A05_01'
    if code not in keys(machine['operation_ids']) or ident not in keys(operation['machine_ids']):
        return f'{code} отсутствует в пересечении A05_01 и A05_02'
    size = expected_size if code == 'OP80' else job['stock_mm']
    if any(v > float(machine[f'capacity_{axis}_mm']) for v, axis in zip(size, 'xyz')):
        return 'габарит превышает рабочую зону A05_01'
    if code in MILLING_OPERATIONS:
        capabilities = machine_capabilities(machine)
        if code in {'OP30', 'OP70'} and 'xy_interpolation' not in capabilities:
            return 'нужна рабочая круговая интерполяция XY, не подтверждённая в A05_01'
        if 'milling' not in capabilities:
            return 'требуется подтверждённая возможность фрезерования в A05_01'
    if any(job['stock_mm'][i] < expected_size[i] for i in range(3)):
        return 'заготовка A03 меньше готовой детали STEP'
    if any(abs(a - b) > .001 for a, b in zip(expected_size, job['finished_mm'])):
        return 'габариты A03 и STEP расходятся'
    blind_setup = operation.get('blind_setup')
    for element in elements:
        if element['status'] != 'matched':
            return element['question']
        if blind_setup:
            setup_issue = validate_setup(machine, blind_setup, element, job['stock_mm'])
            if setup_issue:
                return setup_issue
            for row in element['requirements']:
                parameter = row['parameter'].casefold()
                if parameter in {'угол_к_z', 'x_оси', 'y_оси', 'z_оси'}:
                    try:
                        _, low, high = control_numbers(row)
                    except ValueError as error:
                        return f"{row['requirement_id']}. {error}"
                    error = (blind_setup['angle_error_deg'] if parameter == 'угол_к_z'
                             else blind_setup['positioning_error_mm'] + float(machine['positioning_limit_mm']))
                    if low is None or high is None or low > 0 or high < 0 or error > min(abs(float(low)), abs(float(high))):
                        return f"{row['requirement_id']}: точность станка и установа не покрывает допуск A02"
        if code in {'OP40', 'OP50', 'OP60', 'OP70'}:
            limit = float(machine['positioning_limit_mm'])
            for row in element['requirements']:
                if row['parameter'].casefold() in {'x_оси', 'y_оси'}:
                    try:
                        _, low, high = control_numbers(row)
                    except ValueError as error:
                        return f"{row['requirement_id']}. {error}"
                    if limit > min(abs(float(low)), abs(float(high))) or low > 0 or high < 0:
                        return f"позиционирование A05_01 не укладывается в {row['requirement_id']}"
                if row['parameter'].casefold().startswith('смещение_центров'):
                    try:
                        displacement, _, _ = control_numbers(row)
                    except ValueError as error:
                        return f"{row['requirement_id']}. {error}"
                    if 2 * hypot(limit, limit) > float(displacement):
                        return f"паспортное позиционирование не укладывается в {row['requirement_id']} при переустанове"
    return ''


def validate_transitions(machine, op, job, elements, catalogs):
    ident = machine['machine_id']
    code = op['operation_id']
    resources, steps, modes = catalogs
    tool_count = set()
    plan = []
    transition_ids = keys(op['transition_ids'])
    blind_setup = op.get('blind_setup')
    if blind_setup and not transition_ids:
        raise ValueError('Глухое отверстие: в A05_02 отсутствует переход обработки')
    if code == 'OP80' and len(transition_ids) < 2:
        raise ValueError('A05_02. Для итогового контроля нужны переходы измерения и записи заключения')
    if code == 'OP80' and len(set(transition_ids)) != len(transition_ids):
        raise ValueError('A05_02. В OP80 повторяются коды переходов')
    for transition_id in transition_ids:
        if transition_id not in steps:
            raise ValueError(f'В A05_03 нет перехода {transition_id}')
        step = steps[transition_id]
        if step['operation_id'] != code:
            raise ValueError(f'A05_03: несогласованная операция для {transition_id}')
        if code == 'OP80' and (not step['action'] or step['cutting_resource_id']):
            raise ValueError(f'A05_03. {transition_id} должен описывать действие контроля без режима резания')
        tool_id = step['tool_id']
        tool = resources.get(tool_id) if tool_id else None
        fixture_ids = keys(step['fixture_ids'])
        unknown = [resource_id for resource_id in (tool_id, *fixture_ids) if resource_id and resource_id not in resources]
        if unknown:
            raise ValueError(f'{transition_id}. В A06_01 отсутствует оснащение {", ".join(unknown)}')
        applicable = [i for i in fixture_ids if ident in keys(resources[i]['machine_ids'])]
        if fixture_ids and not applicable:
            raise ValueError(f'{transition_id}: оснастка {step["fixture_ids"]} несовместима с {ident}')
        fixture = applicable[0] if applicable else None
        resource_code = step['cutting_resource_id']
        holder = None
        chosen = None
        if tool and ident not in keys(tool['machine_ids']):
            raise ValueError(f'{transition_id}: {step["tool_id"]} несовместим с {ident}')
        if resource_code:
            fitting = [row for row in modes if row['cutting_resource_id'] == resource_code and row['tool_id'] == step['tool_id']
                       and row['material'] == job['material'] and ident in keys(row['machine_ids'])]
            if len(fitting) != 1:
                raise ValueError(f'{transition_id}: нет однозначного режима {resource_code} для {job["material"]}/{ident}')
            mode = fitting[0]
            holder = blind_setup['holder_id'] if blind_setup else ('AH02' if step['tool_id'] == 'T01' else 'AH01')
            if holder not in resources or ident not in keys(resources[holder]['machine_ids']):
                raise ValueError(f'{transition_id}: нет совместимой оправки {holder}')
            tool_count.add(step['tool_id'])
            chosen = {}
            for name, lo, hi, cap in [
                ('n_rpm', 'n_min_rpm', 'n_max_rpm', 'max_spindle_rpm'),
                ('feed_mm_min', 'feed_min_mm_min', 'feed_max_mm_min', 'max_feed_mm_min'),
                ('ap_mm', 'ap_min_mm', 'ap_max_mm', ''),
            ]:
                limits = numeric_range(mode, lo, hi, machine.get(cap))
                chosen[name] = round(sum(limits) / 2, 4) if limits else None
                chosen[name + '_range'] = limits
            chosen['code'] = resource_code
            tool_diameter = float(tool['diameter_mm'])
            reach = float(tool['work_length_mm'])
            if code in {'OP40', 'OP50', 'OP60'}:
                for element in elements:
                    if code in {'OP40', 'OP60'} and abs(element['diameter'] - tool_diameter) > .001:
                        raise ValueError(f'{transition_id}: диаметр {tool_diameter:g} мм не подходит к {element["diameter"]:g} мм из STEP')
                    if code == 'OP50' and tool_diameter >= element['diameter']:
                        raise ValueError(f'{transition_id}: нет припуска на развёртывание')
                    if reach <= element['depth']:
                        raise ValueError(f'{transition_id}: рабочая длина {reach:g} мм без запаса на выход')
            if code == 'OP20' and reach < job['finished_mm'][2]:
                raise ValueError(f'{transition_id}: недостаточна рабочая длина для контура')
            for element in elements:
                if code in {'OP25', 'OP30', 'OP70'} and reach < element['depth']:
                    raise ValueError(f'{transition_id}: рабочая длина не перекрывает глубину')
                if code == 'OP30' and (not element['radii'] or tool_diameter / 2 > min(element['radii']) or
                                       tool_diameter >= min(element['width'], element['length'])):
                    raise ValueError(f'{transition_id}: диаметр инструмента не подходит к стенкам или радиусу кармана')
                if code == 'OP70' and tool_diameter >= element['diameter']:
                    raise ValueError(f'{transition_id}: инструмент не помещается внутри цилиндрической ступени')
        if blind_setup:
            if chosen is None:
                raise ValueError('Глухое отверстие: не подтверждён режим резания A06_02')
            for element in elements:
                validate_cutter(blind_setup, element, tool, fixture, chosen, job)
        plan.append({'code': transition_id, 'action': step['action'], 'tool_id': step['tool_id'], 'holder': holder,
                     'fixture': fixture, 'mode': chosen, 'source': 'A05_03, A06_01, A06_02'})
    if len(tool_count) > int(machine['tool_slots']):
        raise ValueError('число требуемых станочных инструментов превышает число гнёзд A05_01')
    return plan


def control_instrument_issue(row, feature, instrument, approved, station, bounds):
    requested = row['measurement_id']
    if not requested:
        return 'В A02 отсутствует средство контроля'
    if not instrument:
        return f'{requested} отсутствует в A06_01'
    if instrument['category'].casefold() not in MEASUREMENT_CATEGORIES:
        return f'{requested} не является средством контроля по A06_01'
    if requested not in approved:
        return f'{requested} отсутствует в перечне средств контроля OP80 в A05_02'
    if station and station not in keys(instrument['machine_ids']):
        return f'{requested} несовместим с рабочим местом {station} по A06_01'
    if requested == 'INS-04':
        limits = DIAMETER_RANGE.search(instrument['description'])
        if not limits:
            return 'Диапазон INS-04 не указан в A06_01'
        if not row['parameter'].casefold().startswith('диаметр') or row['unit'].casefold() not in {'mm', 'мм'}:
            return 'INS-04 в A06_01 предназначен для обмера внутреннего диаметра в мм'
        minimum, maximum = (Decimal(limit.replace(',', '.')) for limit in limits.groups())
        if bounds and not minimum <= bounds[0] <= bounds[1] <= maximum:
            return f'Пределы годности выходят за диапазон INS-04 {limits[0]} по A06_01'
    if requested == 'INS-05' and feature.get('kind') in {'hole', 'counterbore', 'blind_hole'} and feature['diameter'] < 8:
        return 'Диаметр вне области применения щупа INS-05 по A06_01'
    return ''


def control_plan(geometry, resources, operation, station):
    controls, questions = [], []
    approved = set(keys(operation['measurement_ids']))
    for ident, feature in geometry['elements'].items():
        for row in feature['requirements']:
            instrument = resources.get(row['measurement_id'])
            notes, bounds = [], None
            label = f"{row['requirement_id']} / {ident}"
            try:
                number, low, high = control_numbers(row)
                if low is not None:
                    bounds = number + low, number + high
            except ValueError as error:
                notes.append(str(error))
                questions.append(f"{label}. Какие пределы годности применить к параметру «{row['parameter']}»? {error}.")
            instrument_issue = control_instrument_issue(row, feature, instrument, approved, station, bounds)
            if instrument_issue:
                instrument = None
                notes.append(instrument_issue)
                questions.append(f'{label}. Какое средство контроля подходит? {instrument_issue}.')
            if feature['status'] != 'matched':
                notes.append('Сверить привязку STEP')
            controls.append({'id': row['requirement_id'], 'element': ident, 'requirement': row,
                             'instrument': instrument, 'note': '. '.join(notes)})
    return controls, questions


def unconfirmed_blind_holes(elements, ids, key=UNCONFIRMED_BLIND_HOLES):
    features = []
    for ident in ids:
        hole = elements[ident]
        axis = ', '.join(f'{value:.4g}' for value in hole['axis'])
        features.append(f"{ident} Ø{hole['diameter']:g} мм, глубина {hole['depth']:g} мм, ось ({axis})")
    reason = (f'В штатных операциях A05 не подтверждён способ обработки для {". ".join(features)}. '
              'Укажите применимый станок и установ по A05, инструмент и режим по A06.')
    return {
        'key': key, 'code': '—', 'name': 'Обработка глухих отверстий',
        'number': '', 'elements': ids, 'machine': None, 'workplace': 'Требуется решение',
        'status': 'blocked', 'reason': reason, 'rejections': {}, 'candidates': [],
        'setup_min': '', 'piece_min': '', 'measurement': '', 'transfer': None,
    }, {'setup': '', 'transitions': [], 'controls': []}


def operation_reference(item):
    return item['name'] if item['code'] == '—' else item['code']


def analyze(job, geometry, forecast, catalogs, availability, norms):
    machines = index(catalogs['machines'], 'machine_id')
    operations = index(catalogs['operations'], 'operation_id')
    transition_defs = index(catalogs['transitions'], 'transition_id')
    resources = index(catalogs['resources'], 'resource_id')
    transition_catalogs = resources, transition_defs, catalogs['modes']
    override = {row['machine_id']: row['available'] for row in availability}
    targets = targets_by_op(geometry, float(resources['T03']['diameter_mm']), float(resources['T05']['diameter_mm']))
    questions = []
    sequence = ['OP10', 'OP20', 'OP25', 'OP30', 'OP40', 'OP50', 'OP60', 'OP70', 'OP75', 'OP80']
    sequence = [code for code in sequence if targets[code] or code in {'OP75', 'OP80'}]
    blind_ids = [ident for ident, feature in geometry['elements'].items() if feature.get('kind') == 'blind_hole']
    blind_codes = [code for code, op in operations.items() if op.get('blind_setup')]
    schedule = [(code, targets[code], None) for code in sequence]
    if blind_ids:
        position = sequence.index('OP75')
        if blind_codes:
            schedule[position:position] = [(UNCONFIRMED_BLIND_HOLES, [ident], f'blind-hole-{number}')
                                           for number, ident in enumerate(blind_ids, 1)]
        else:
            schedule.insert(position, (UNCONFIRMED_BLIND_HOLES, blind_ids, UNCONFIRMED_BLIND_HOLES))
    route, details, feedback = [], {}, []
    previous, first_stop = None, None
    risks = {machine: row['risk'] for machine, row in forecast['risks'].items()}

    def allocate(code, target_ids, key=None, move=None, events=None):
        operation_questions, operation_feedback = (questions, feedback) if events is None else events
        key = key or code
        op = operations[code]
        allowed, rejected = {}, {}
        features = [geometry['elements'][i] for i in target_ids]
        for ident, machine in machines.items():
            failure = validate_machine(machine, op, job, features, geometry['dimensions_mm'], override)
            observed = forecast['risks'].get(ident)
            if not failure and observed:
                if observed['active_failure']:
                    failure = 'A09: отказ активен в момент прогноза'
                else:
                    state = (observed.get('observation') or {}).get('state')
                    age = observed.get('age_hours')
                    if age is not None and 0 <= age <= OBSERVATION_FRESHNESS_HOURS and state in STOPPED_STATES:
                        failure = f'A08/A10_01: свежее показание оборудования со статусом {state}'
            if failure:
                rejected[ident] = failure
                continue
            try:
                allowed[ident] = validate_transitions(machine, op, job, features, transition_catalogs)
            except ValueError as failure:
                rejected[ident] = str(failure)
                operation_feedback.append({'operation': code, 'machine_id': ident, 'reason': str(failure), 'returned_to': 'route'})
        selected = min(allowed, key=lambda ident: (risks.get(ident) if risks.get(ident) is not None else 2,
                                                   ident != previous, ident)) if allowed else None
        controls, control_questions = control_plan(geometry, resources, op, selected) if code == 'OP80' else ([], [])
        operation_questions.extend(control_questions)
        status = 'ready'
        if not selected:
            status = 'blocked'
            candidate_reasons = '; '.join(f'{ident}: {rejected.get(ident, "нет строки A05_01")}' for ident in keys(op['machine_ids']))
            reason = f'Способ выполнить {code} не обоснован. {candidate_reasons}'
        elif any(r['note'] for r in controls):
            status = 'review'
            reason = 'План контроля подготовлен. Технологу нужно подтвердить критерии или средства измерений в помеченных строках.'
        elif selected in risks and (risks[selected] is None or risks[selected] >= HIGH):
            status = 'review'
            score = risks[selected]
            other = ', '.join(ident for ident in allowed if ident != selected)
            reason = f'{selected} проходит проверки A05 и A06. '
            if not other:
                reason += 'Других допустимых станков нет. '
            percentage = f'{score:.2%}'.replace('.', ',') if score is not None else ''
            reason += (f'Прогноз отказа на 24 часа — {percentage}. Порог согласования — {HIGH:.0%}.' if score is not None
                       else 'Свежая оценка риска отсутствует.')
            operation_questions.append(f'{code}: допускается ли назначение {selected} при этих показаниях и доступных альтернативах? {reason}')
        elif move:
            reason = f'Передать в FX03 с {move[0]} на {move[1]}.'
        else:
            rank = ', '.join(f'{ident} {risks[ident]:.2%}' for ident in allowed if risks.get(ident) is not None)
            reason = 'Доступность, A05 и A06 подтверждены. ' + (f'Сравнение риска среди допустимых: {rank}.' if rank else 'Выбрано указанное в A05 рабочее место.')
        item = {'key': key, 'code': code, 'name': op['operation_name'], 'number': '', 'elements': target_ids,
                'machine': selected, 'workplace': machines[selected]['model'] if selected else 'Требуется решение',
                'status': status, 'reason': reason, 'rejections': rejected, 'candidates': list(allowed),
                'setup_min': op['setup_min_per_batch'], 'piece_min': op['piece_min'], 'measurement': op['control'],
                'transfer': list(move) if move else None}
        setup_text = SETUPS.get(code, 'Защита поверхностей в межоперационном лотке FX03.')
        if op.get('blind_setup'):
            angle = features[0]['axis_angle_deg']
            setup_text = f"{op['blind_setup']['setup']} Угол оси к Z по STEP {angle:.2f}°."
        detail = {'setup': setup_text if selected or not op.get('blind_setup') else '',
                  'transitions': allowed[selected] if selected else [], 'controls': controls}
        return item, detail

    def allocate_blind(target_ids, key):
        first = geometry['elements'][target_ids[0]]
        options = []
        for code in blind_codes:
            if operations[code]['blind_setup']['entry_side'] != first['side']:
                continue
            events = [], []
            op, detail = allocate(code, target_ids, key, events=events)
            options.append((op, detail, events))
        if not options:
            return unconfirmed_blind_holes(geometry['elements'], target_ids, key)
        feasible = [option for option in options if option[0]['machine'] is not None]
        if feasible:
            def rank(option):
                machine = option[0]['machine']
                risk = risks.get(machine)
                return (risk if risk is not None else 2, machine != previous, machine, option[0]['code'])

            op, detail, events = min(feasible, key=rank)
        else:
            op, detail, events = options[0]
        questions.extend(events[0])
        feedback.extend(events[1])
        return op, detail

    for code, target_ids, key in schedule:
        if code == UNCONFIRMED_BLIND_HOLES:
            op, detail = allocate_blind(target_ids, key)
        else:
            op, detail = allocate(code, target_ids, key)
        if first_stop is not None:
            op.update(machine=None, workplace='Ожидает выполнения', status='waiting',
                      reason=f'Продолжение после разблокировки {operation_reference(first_stop)}. {op["reason"]}')
            detail['transitions'] = []
        elif previous and op['machine'] and op['machine'] != previous:
            move, move_detail = allocate('OP15', [], f"OP15-{op['key']}", (previous, op['machine']))
            route.append(move)
            details[move['key']] = move_detail
            if move['status'] == 'blocked':
                first_stop = move
                op.update(status='waiting', machine=None, workplace='Ожидает перемещения',
                          reason=f'Перед {operation_reference(op)} недоступно обязательное перемещение OP15.')
                detail['transitions'] = []
        if first_stop is None and op['status'] == 'blocked':
            first_stop = op
        if code == 'OP80':
            prerequisites = [item['code'] for item in route if item['status'] == 'review']
            op['control_prerequisites'] = prerequisites
            if op['status'] == 'waiting':
                op['reason'] = f'План измерений сохранён. Итоговый контроль ожидает возобновления маршрута после {operation_reference(first_stop)}.'
            elif op['status'] in {'ready', 'review'} and prerequisites:
                codes = ', '.join(prerequisites)
                op['reason'] += f' Итоговый контроль выполнить после решения технолога по операциям {codes} и завершения обработки.'
                questions.append(f'OP80. Утверждены ли операции {codes}, от которых зависит допуск детали к итоговому контролю?')
            if not op['machine']:
                detail['setup'] = ''
        route.append(op)
        details[op['key']] = detail
        if op['machine']:
            previous = op['machine']
    for i, op in enumerate(route, 1):
        op['number'] = f'{i * 10:03d}'
        if op['status'] == 'blocked':
            questions.append(f"{op['number']} / {operation_reference(op)}: какое оснащение или согласованный способ даст продолжить маршрут? {op['reason']}")
    if any(op['status'] in {'ready', 'review'} and op['code'] in SETUPS for op in route):
        questions.append('Какие опоры, прижимы, вылет инструмента и зазор выхода подтверждены для выбранных установов? A06 не содержит размеров сборок и оснастки.')
    stop = f"Остановлено на {first_stop['number']} / {operation_reference(first_stop)}. {first_stop['reason']}" if first_stop else ''
    rule_ids = [r['id'] for r in norms['rules'] if r['id'] in {'N06', 'U02', 'U03', 'U04', 'U05'}]
    return {'operations': route, 'stop': stop, 'risk_review_threshold': HIGH, 'norms': rule_ids}, {
        'operations': details, 'questions': questions, 'feedback': feedback, 'norms': rule_ids}
