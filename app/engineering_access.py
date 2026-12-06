"""Expose the geometric and catalog checks behind a selected tool approach."""

from math import hypot

from planning import control_numbers, index


def number(value, figures=5):
    return f'{float(value):.{figures}g}'.replace('.', ',')


def dimensions(values):
    return ' × '.join(number(value) for value in values)


def check(source, name, detail):
    return {'source': source, 'name': name, 'detail': detail}


def tool_checks(operation, step_name, tool, feature):
    diameter, length = float(tool['diameter_mm']), float(tool['work_length_mm'])
    nominal, depth = feature['diameter'], feature['depth']
    if operation == 'OP70' and diameter < nominal and length >= depth:
        fit = f'Диаметр фрезы {number(diameter)} < {number(nominal)} мм. Рабочая длина {number(length)} ≥ глубины {number(depth)} мм.'
    elif operation == 'OP60' and abs(diameter - nominal) <= .001 and length > depth:
        fit = f'Развёртка Ø{number(diameter)} мм соответствует отверстию Ø{number(nominal)} мм. Рабочая длина {number(length)} > глубины {number(depth)} мм.'
    else:
        return []
    return [check(f'A06_01 · {tool["resource_id"]}, STEP', f'{step_name} · размер инструмента', fit)]


def positioning_check(machine, feature):
    limit = float(machine['positioning_limit_mm'])
    bound = 2 * hypot(limit, limit)
    rows = (row for row in feature['requirements'] if row['parameter'].casefold().startswith('смещение_центров'))
    evidence = []
    for row in rows:
        maximum, _, _ = control_numbers(row)
        if bound <= float(maximum):
            evidence.append(check(
                f'A05_01 · {machine["machine_id"]}, A02 · {row["requirement_id"]}',
                'Паспортное позиционирование при переустанове',
                f'При пределе {number(limit)} мм по каждой оси оценка 2 × √2 × {number(limit)} ≈ '
                f'{number(bound, 3)} мм. Допуск на смещение центров ≤ {number(maximum)} мм. '
                'Расчёт учитывает только паспортную составляющую станка.'))
    return evidence


def build(result, geometry, catalogs):
    """Record evidence for the selected setup without changing route decisions."""
    machines = index(catalogs['machines'], 'machine_id')
    operations = index(catalogs['operations'], 'operation_id')
    transitions = index(catalogs['transitions'], 'transition_id')
    tools = index(catalogs['resources'], 'resource_id')
    inspection = {row['id']: row for op in result['cards'] for row in op['controls']}
    evidence = {}
    for op in result['cards']:
        code = op['code']
        if code not in {'OP60', 'OP70'} or op['status'] not in {'ready', 'review'} or not op['machine']:
            continue
        machine = machines[op['machine']]
        stock = dimensions(result['job']['stock_mm'])
        capacity = dimensions(machine[f'capacity_{axis}_mm'] for axis in 'xyz')
        rows = [check(f'A05_01 · {op["machine"]}, A03', 'Габариты заготовки',
                      f'Заготовка {stock} мм входит в паспортную зону {capacity} мм.'),
                check(f'A05_02 · {code}', 'Допущенные рабочие места',
                      f'{op["machine"]} входит в список {operations[code]["machine_ids"].replace("|", ", ")}.')]
        for element_id in op['elements']:
            feature = geometry['elements'][element_id]
            faces = ', '.join(f'#{face}' for face in feature['step_ids'])
            rows.append(check(f'STEP · {faces}', element_id, feature['evidence']))
            for step in op['transitions']:
                resource = transitions[step['code']]['tool_id']
                if resource:
                    rows.extend(tool_checks(code, step['code'], tools[resource], feature))
            if code == 'OP70':
                rows.extend(positioning_check(machine, feature))
            for requirement in feature['requirements']:
                control = inspection.get(requirement['requirement_id'])
                if control and control['instrument']:
                    rows.append(check(f'A02 · {control["id"]}, A06_01 · {control["instrument"]}',
                                      'Запланированное измерение', control['criterion']))
        for step in op['transitions']:
            source = f'A05_03 · {step["code"]}, A06_01'
            detail = f'{step["action"]}. Оснащение {step["tooling"]}.'
            if transitions[step['code']]['cutting_resource_id']:
                source += ', A06_02'
                detail += f' {step["mode"]}'
            rows.append(check(source, f'Переход {step["code"]}', detail))
        movement = 'при подводе фрезы к ступени' if code == 'OP70' else 'при выходе развёртки'
        evidence[op['key']] = {
            'setup': op['setup'], 'checks': rows,
            'question': f'Подтвердите размещение опор и прижимов, фактический вылет инструмента и зазоры {movement}. '
                        'Для проверки по сборкам нужны их размеры и схема установа.'}
    return evidence
