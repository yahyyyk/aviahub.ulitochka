"""Convert auditable outputs of the workshop roles to the A07 report views."""

from decimal import Decimal
import re

from planning import control_numbers

OP_CODES = {'OP10': 'плоскости', 'OP20': 'контур', 'OP25': 'продольный уступ', 'OP30': 'верхний карман',
            'OP40': 'сверление', 'OP50': 'подготовка под развёртывание', 'OP60': 'развёртывание',
            'OP70': 'нижняя ступень', 'OP75': 'зачистка'}
FEATURE_OPERATIONS = {'datum': ('OP10', 'OP20'), 'envelope': ('OP20', 'OP10'), 'hole': ('OP60', 'OP40'),
                      'ledge': ('OP25',), 'pocket': ('OP30',), 'counterbore': ('OP70',)}
DIAGRAM_FEATURES = {'hole': 'Сквозное отверстие', 'pocket': 'Верхний карман', 'ledge': 'Продольный уступ',
                    'counterbore': 'Нижняя цилиндрическая ступень'}
REQUIREMENT_LABELS = {
    'Диаметр': 'Диаметр', 'X_оси': 'X оси', 'Y_оси': 'Y оси', 'Ширина_X': 'Ширина X', 'Длина_Y': 'Длина Y',
    'Глубина_от_верха': 'Глубина от верха', 'X_центра': 'X центра', 'Y_центра': 'Y центра',
    'Радиус_скруглений': 'Радиус скруглений', 'Ширина_от_торца_Xmax': 'Ширина от Xmax',
    'Диаметр_ступени': 'Диаметр ступени', 'Глубина_от_A': 'Глубина от A',
    'Смещение_центров_относительно_H01_макс': 'Смещение оси от H01',
}


def compact(value):
    return f'{value:g}' if isinstance(value, (int, float)) else str(value)


def explain_risk_reason(reason):
    # Older saved reports use this shorter wording for a station's prediction.
    return re.sub(r'Риск (\d+(?:[.,]\d+)?%) при пороге передачи технологу (\d+%)\.',
                  lambda match: f'Прогноз отказа на 24 часа — {match[1].replace(".", ",")}. '
                                f'Порог согласования — {match[2]}.', reason)


def control_for_display(cards):
    prerequisites = []
    for op in cards:
        if op['code'] != 'OP80':
            if op['status'] == 'review':
                prerequisites.append(op['code'])
            continue
        if 'control_status_text' in op:
            return op
        # Older reports contain the checks but use machining statuses for OP80.
        if op['status'] != 'ready':
            return {**op, 'control_status_text': op['status_text']}
        if prerequisites:
            codes = ', '.join(prerequisites)
            return {**op, 'control_status_text': 'Ожидает решения технолога',
                    'reason': f'План рассчитан. Провести контроль после согласования {codes} и обработки детали.'}
        return {**op, 'control_status_text': 'План контроля рассчитан'}
    return None


def ru_number(value, decimals=None):
    value = Decimal(str(value))
    return (format(value, f'.{decimals}f') if decimals is not None else format(value, 'f')).replace('.', ',')


def criterion(requirement):
    bases = ' · базы ' + '/'.join(requirement['reference_bases'].split('|')) if requirement['reference_bases'] else ''
    unit = {'um': 'мкм', 'mm': 'мм'}.get(requirement['unit'], requirement['unit'])
    try:
        value, low, high = control_numbers(requirement)
    except ValueError:
        return 'Требуется уточнить критерий A02' + bases
    if isinstance(value, str):
        text = value
    elif low is None:
        text = f'≤ {ru_number(value)}'
    else:
        precision = max(0, *(-number.as_tuple().exponent for number in (value, low, high)))
        text = f'{ru_number(value + low, precision)}–{ru_number(value + high, precision)}'
    return ' '.join(filter(None, (text, unit))) + bases


def sign(value):
    return ru_number(value) if Decimal(str(value)) < 0 else '+' + ru_number(value)


def requested_dimension(requirement, label):
    try:
        value, low, high = control_numbers(requirement)
    except ValueError:
        return None
    return f'{label} {ru_number(value)} мм ({sign(low)} / {sign(high)})' if low is not None else None


def questions_for_geometry(job, dimensions, items):
    questions = list(items)
    expected = job['finished_mm']
    if len(dimensions) == 3 and any(abs(a - b) > 0.001 for a, b in zip(dimensions, expected)):
        questions.append(f'Габариты STEP {dimensions} мм расходятся с A03 {expected} мм. Какой комплект утверждён для этой детали?')
    return questions


def agent_outcomes(norms, geometry_count, forecast_count, route_count, transition_count):
    return [
        {'label': '1 · Нормативы', 'file': 'norms.json', 'summary': f'{len(norms["rules"])} пунктов A04, две формы A07', 'consumer': 'Маршрут, переходы и документы'},
        {'label': '2 · Геометрия', 'file': 'inputs-and-geometry.json', 'summary': f'{geometry_count} связей A02 со STEP и габариты', 'consumer': 'Маршрут, переходы и контроль'},
        {'label': '6 · Прогноз отказов', 'file': 'forecast.json', 'summary': f'{forecast_count} прогноза, метки и временная проверка', 'consumer': 'Выбор среди допустимых станков'},
        {'label': '3 · Маршрут', 'file': 'route.json', 'summary': f'{route_count} операций и причин назначения', 'consumer': 'Проверка переходов и МК'},
        {'label': '4 · Переходы, инструмент и режимы', 'file': 'transitions.json', 'summary': f'{transition_count} переходов, режимы, контроль и возвраты', 'consumer': 'Пересмотр маршрута и ОК'},
        {'label': '5 · Документация', 'file': 'documentation.json', 'summary': 'МК, ОК, ОК-ТК, сводка прогноза и вопросы', 'consumer': 'Технолог'},
    ]


def number_text(number):
    return '—' if number is None else compact(number).replace('.', ',')


def step_card(step, targets):
    tools = ' + '.join(key for key in (step['tool_id'], step['holder'], step['fixture']) if key)
    selected = step['mode']
    format_limit = lambda limit: '–'.join(number_text(x) for x in limit) if limit else '—'
    mode = 'Режим резания не применяется'
    if selected:
        mode = (f"n {number_text(selected['n_rpm'])} об/мин · F {number_text(selected['feed_mm_min'])} мм/мин · "
                f"ap {number_text(selected['ap_mm'])} мм. A06_02 {selected['code']}\n"
                f"Допустимо n {format_limit(selected['n_rpm_range'])}, F {format_limit(selected['feed_mm_min_range'])}, "
                f"ap {format_limit(selected['ap_mm_range'])}.")
    return {'code': step['code'], 'action': step['action'], 'tooling': tools or '—', 'mode': mode, 'control': targets}


def control_card(control):
    requirement = control['requirement']
    instr = control['instrument']
    methods = {'INS-01': 'Контактный обмер габарита', 'INS-02': 'Контактный обмер толщины',
               'INS-03': 'Координатное измерение от баз A02', 'INS-04': 'Внутренний обмер диаметра',
               'INS-05': 'Измерение Ra контактным щупом', 'INS-06': 'Визуальный осмотр'}
    if instr:
        ident = instr['resource_id']
        method = methods.get(ident)
        source = f"{instr['description']} ({ident}, A06_01)"
        if method:
            source = f'{method}. {source}'
    else:
        requested = requirement['measurement_id']
        source = f'{requested} из A02 требует подтверждения' if requested else 'Средство измерения требуется уточнить'
    if control['note']:
        source = f"{source}. {control['note']}"
    return {'id': control['id'], 'element': control['element'], 'parameter': requirement['parameter'],
            'criterion': criterion(requirement) + (f". {requirement['note']}" if 'Смещение_центров' in requirement['parameter'] and requirement['note'] else ''),
            'method': source, 'instrument': requirement['measurement_id'], 'note': control['note']}


def for_cards(route, transitions, geometry):
    status_text = {'ready': 'Назначено', 'review': 'Решение технолога', 'blocked': 'Остановлено', 'waiting': 'Ожидает'}
    cards = []
    for op in route['operations']:
        detail = transitions['operations'][op['key']]
        code = op['code']
        card = f"{'ОК-ТК' if code == 'OP80' else 'ОК'}-{op['number']}"
        targets = str(op['measurement'])
        if op['elements'] and code != 'OP80':
            elements = [r for key in op['elements'] for r in geometry['elements'][key]['requirements']]
            if code == 'OP10':
                elements = [row for row in elements if row['element_id'] == 'A' or row['parameter'] == 'Толщина_Z']
            elif code == 'OP20':
                elements = [row for row in elements if row['parameter'] != 'Толщина_Z']
            elif code == 'OP50':
                elements = [row for row in elements if row['parameter'] in {'X_оси', 'Y_оси'}]
            ids = ', '.join(r['requirement_id'] for r in elements)
            targets = f'{", ".join(op["elements"])} · A02 {ids}. {targets}. Связанная ОК-ТК.'
        detail_rows = [step_card(step, targets) for step in detail['transitions']]
        card_data = {**op, 'status_text': status_text[op['status']], 'card': card, 'setup': detail['setup'],
                     'transitions': detail_rows, 'controls': [control_card(row) for row in detail['controls']]}
        if code == 'OP80':
            display_status = card_data['status_text']
            if op['status'] == 'ready':
                display_status = 'Ожидает решения технолога' if op.get('control_prerequisites') else 'План контроля рассчитан'
            card_data['control_status_text'] = display_status
        cards.append(card_data)
    return cards


def forecast_summary(forecast, cards, route):
    rows = []
    for machine, item in forecast['risks'].items():
        features = item['features']
        risk = item['risk']
        relevant = [op for op in cards if op['code'] in OP_CODES and machine in op['candidates']]
        selected = ', '.join(op['code'] for op in relevant if op['machine'] == machine and op['status'] == 'ready')
        review = ', '.join(op['code'] for op in relevant if op['machine'] == machine and op['status'] == 'review')
        other = ', '.join(op['code'] for op in relevant if op['machine'] and op['machine'] != machine)
        gated = [op['code'] for op in cards if 'A10_03' in op['rejections'].get(machine, '') and op['code'] in OP_CODES]
        uses = []
        if selected:
            uses.append('Назначен: ' + selected)
        if review:
            uses.append('На согласование: ' + review)
        if other:
            uses.append('Допустим, выбран другой вариант: ' + other)
        if gated:
            uses.append('Исключён по A10_03 до сравнения рисков')
        if not uses:
            uses.append('Назначение отсутствует')
        stamp = item['observed_at'].replace('T', ' ')
        evidence = (f"{stamp}. RMS {number_text(features['vibration_rms_mm_s'])} мм/с, "
                    f"нагрузка {number_text(features['spindle_load_pct'])}%, "
                    f"температура {number_text(features['spindle_temp_c'])} °C, предупреждения {number_text(features['warning_count'])}.")
        rows.append({'machine': machine, 'risk_text': f'{risk:.2%}'.replace('.', ',') if risk is not None else 'Нет прогноза',
                     'evidence': evidence, 'influence': '. '.join(uses) + '.'})
    validation = forecast['validation']
    metrics = [[label, f'{validation["model"][key]:.4f}', f'{validation["baseline"][key]:.4f}']
               for key, label in [('brier', 'Brier score'), ('roc_auc', 'ROC AUC')] if validation['model'][key] is not None]
    moment = forecast['moment'].replace('T', ' ')
    notes = [
        f"Обучение {validation['train_start'][:10]}–{validation['train_end'][:10]}: "
        f"{validation['train_count']} окон, {validation['train_positive']} меток отказа.",
        f"Проверка {validation['test_start'][:10]}–{validation['test_end'][:10]}: "
        f"{validation['test_count']} окон, {validation['test_positive']} меток отказа. Граница {validation['boundary'][:10]}.",
        f"Порог передачи технологу {route['risk_review_threshold']:.0%} выбран для демо. Оценка относится к риску на ближайшие 24 часа.",
        *forecast['notes'],
    ]
    return {'model': forecast['model'], 'moment': moment, 'rows': rows, 'metrics': metrics, 'notes': notes}


def geometry_text(feature):
    if feature['status'] != 'matched':
        return feature['question']
    ids = ', '.join(f'#{i}' for i in feature['step_ids'])
    return f"Грани {ids}. {feature['evidence']}"


def feature_operation(cards, key, kind):
    machining = [op for op in cards if op['code'] != 'OP80' and key in op['elements']]
    return next((op for code in FEATURE_OPERATIONS.get(kind, ()) for op in machining if op['code'] == code),
                machining[0] if machining else None)


def trace(cards, geometry):
    controls = {r['id']: r for op in cards for r in op['controls']}
    shown = []
    for key, feature in geometry['elements'].items():
        reqs = feature['requirements']
        if not reqs:
            continue
        chosen = feature_operation(cards, key, feature.get('kind'))
        show_all = feature['status'] != 'matched' or feature.get('kind') in {'counterbore', 'blind_hole'}
        main_row = next((r for r in reqs if r['parameter'] == 'Радиус_скруглений'), reqs[0])
        for row in reqs if show_all else [main_row]:
            control = controls.get(row['requirement_id'])
            if control:
                control_text = ' · '.join(filter(None, (control['criterion'], control['instrument'], control['note'])))
            else:
                control_text = criterion(row)
            shown.append({'requirement': f"{row['requirement_id']} · {key} · {row['parameter']}",
                          'geometry': geometry_text(feature),
                          'operation': f"{chosen['number']} / {chosen['code']} · {chosen['machine'] or chosen['status_text']}" if chosen else 'Требуется решение',
                          'tool': ' / '.join(dict.fromkeys(t['tooling'] for t in chosen['transitions'])) if chosen and chosen['transitions'] else '—',
                          'control': control_text})
    return shown


def diagram_requirement(row):
    parameter = row['parameter']
    label = REQUIREMENT_LABELS.get(parameter, parameter.replace('_', ' '))
    if parameter == 'Ra_макс':
        surface = {'Дно кармана': 'дна', 'Цилиндрическая поверхность': 'стенки'}.get(row['locator'])
        label = f'Ra {surface}' if surface else 'Ra'
    limit, _, bases = criterion(row).partition(' · базы ')
    return {'id': row['requirement_id'], 'label': label, 'limit': limit,
            'instrument': row['measurement_id'], 'bases': bases}


def diagram_measurements(feature):
    n = number_text
    kind = feature['kind']
    if kind == 'pocket':
        values = [f"{n(feature['width'])} × {n(feature['length'])} мм", f"Глубина {n(feature['depth'])} мм",
                  f"Дно Z {n(feature['z'])} мм", f"Центр X {n(feature['x'])} / Y {n(feature['y'])} мм"]
        return values + [f"R{n(radius)} мм" for radius in feature['radii']]
    if kind == 'ledge':
        return [f"Ширина {n(feature['width'])} мм", f"Глубина {n(feature['depth'])} мм",
                f"Стенка X {n(feature['x'])} мм"]
    values = [f"Ø {n(feature['diameter'])} мм", f"Ось X {n(feature['x'])} / Y {n(feature['y'])} мм"]
    if kind == 'counterbore':
        values.append(f"Глубина от A {n(feature['depth'])} мм")
    return values


def diagram_for(cards, geometry):
    """Return STEP and A02 evidence for the interactive projection, independently of the PDF sketch."""
    mx, my, _ = geometry['bounds_mm']
    projection = {'rectangle': [mx[0], my[0], mx[1], my[1]], 'holes': [], 'pockets': [], 'step_lines': [],
                  'counterbores': [], 'target': None, 'elements': {}}
    for key, feature in geometry['elements'].items():
        kind = feature.get('kind')
        if feature['status'] != 'matched' or kind not in DIAGRAM_FEATURES:
            continue
        if kind == 'hole' or kind == 'counterbore':
            shape = {'id': key, **{axis: feature[axis] for axis in ('x', 'y', 'diameter')}}
            projection['holes' if kind == 'hole' else 'counterbores'].append(shape)
        elif kind == 'ledge':
            projection['step_lines'].append({'id': key, 'x': feature['x']})
        elif len(feature['radii']) <= 1:
            projection['pockets'].append({'id': key, 'rectangle': feature['rectangle'],
                                          'radius': next(iter(feature['radii']), 0)})
        else:
            continue
        op = feature_operation(cards, key, kind)
        if kind == 'hole' and op and op['code'] == 'OP60' and projection['target'] is None:
            projection['target'] = {'id': key}
        projection['elements'][key] = {
            'kind': kind, 'title': DIAGRAM_FEATURES[kind], 'step_ids': feature['step_ids'],
            'measurements': diagram_measurements(feature),
            'requirements': [diagram_requirement(row) for row in feature['requirements']],
            'operation': {k: op[k] for k in ('number', 'code', 'machine', 'status_text')} if op else None,
        }
    return projection if projection['elements'] else None


def sketch_for(cards, geometry):
    selected = next((row for row in cards if row['code'] == 'OP60' and row['machine'] and row['transitions']), None)
    if selected is None or not selected['elements']:
        return None
    features = geometry['elements']
    target_id = selected['elements'][0]
    target = features[target_id]
    if target['status'] != 'matched':
        return None
    names = {'Диаметр': 'Ø', 'X_оси': 'X от B', 'Y_оси': 'Y от C'}
    annotations = [requested_dimension(row, names[row['parameter']]) for row in target['requirements'] if row['parameter'] in names]
    mx, my, _ = geometry['bounds_mm']
    selected['sketch'] = f"КЭ-{selected['number']}"
    holes = [{'id': key, 'x': f['x'], 'y': f['y'], 'diameter': f['diameter']}
             for key, f in features.items() if f.get('kind') == 'hole']
    pockets = [[*f['rectangle'], f['radii'][0]] for f in features.values() if f.get('kind') == 'pocket' and len(f['radii']) == 1]
    return {'rectangle': [mx[0], my[0], mx[1], my[1]], 'holes': holes, 'pockets': pockets,
            'step_lines': [f['x'] for f in features.values() if f.get('kind') == 'ledge'],
            'target': next(f for f in holes if f['id'] == target_id), 'dimensions': [line for line in annotations if line],
            'transition': selected['transitions'][-1]['code']}


def build_result(job, sources, requirements, availability, norms, geometry, forecast, route, transitions):
    cards = for_cards(route, transitions, geometry)
    sketch = sketch_for(cards, geometry)
    dimensions = geometry['dimensions_mm']
    questions = questions_for_geometry(job, dimensions, geometry['questions']) + transitions['questions']
    agents = agent_outcomes(norms, sum(len(f['requirements']) for f in geometry['elements'].values() if f['status'] == 'matched'),
                            len(forecast['risks']), len(cards), sum(len(op['transitions']) for op in cards))
    blind_holes = [
        {'id': ident, 'step_faces': item['step_ids'], 'entry_mm': item['entry_mm'], 'axis': item['axis'],
         'diameter_mm': item['diameter'], 'depth_mm': item['depth'], 'side': item['side']}
        for ident, item in geometry['elements'].items()
        if item['status'] == 'matched' and item.get('kind') == 'blind_hole'
    ]
    return {'job': job, 'sources': sources, 'availability': availability, 'norms': norms, 'dimensions': dimensions,
            **({'blind_holes': blind_holes} if blind_holes else {}),
            'cards': cards, 'questions': list(dict.fromkeys(questions)), 'forecast_view': forecast_summary(forecast, cards, route),
            'stop': route['stop'], 'chain': trace(cards, geometry), 'agents': agents,
            'diagram_data': diagram_for(cards, geometry), 'sketch_data': sketch, 'sketch_file': 'sketch.pdf' if sketch else None}
