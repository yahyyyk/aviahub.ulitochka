"""Catalog and capability checks for the optional blind-hole workshop."""

import json
import math
from pathlib import Path

import inputs

SOURCE = 'TRAINING'
LABEL = 'Учебный синтетический цех'
CATALOG_FILE = Path('data/training/blind_holes.json')
EPS = 1e-5
TABLE_KEYS = {
    'operations': 'operation_id', 'transitions': 'transition_id',
    'resources': 'resource_id', 'modes': 'cutting_resource_id',
}
LEGACY_MACHINE_CAPABILITIES = {
    ('УЦ-CNC-F', 'Фрезерный обрабатывающий центр, 3 оси'): frozenset({'milling', 'xy_interpolation', '3axis'}),
}


def _links(value):
    return [item for item in value.split('|') if item]


def machine_capabilities(machine):
    """Use explicit A05_01 flags or a typed profile of the distributed catalog."""
    if 'capabilities' in machine:
        return frozenset(item.strip() for item in _links(machine['capabilities']))
    identity = machine.get('cnc_type'), machine.get('equipment_type')
    return LEGACY_MACHINE_CAPABILITIES.get(identity, frozenset())


def training_catalogs(base, path):
    with path.open(encoding='utf-8') as file:
        data = json.load(file)
    if not isinstance(data, dict) or set(data) != {'label', *TABLE_KEYS} or data['label'] != LABEL:
        raise ValueError('Учебный цех: ожидается файл дополнения к A05/A06 с маркировкой синтетических данных')
    combined = {key: [dict(row) for row in rows] for key, rows in base.items()}
    for key, id_field in TABLE_KEYS.items():
        required = inputs.FIELDS[inputs.CATALOG[key]].split()
        rows = data[key]
        if not isinstance(rows, list) or not rows:
            raise ValueError(f'Учебный цех: пустой справочник {key}')
        taken = {row[id_field] for row in combined[key]}
        for row in rows:
            if (not isinstance(row, dict) or not all(isinstance(row.get(field), str) for field in required)
                    or not row[id_field].startswith('TR-') or row[id_field] in taken):
                raise ValueError(f'Учебный цех: недопустимая или повторная запись {key}')
            taken.add(row[id_field])
            combined[key].append(row)

    machines = {row['machine_id']: row for row in combined['machines']}
    transitions = {row['transition_id']: row for row in data['transitions']}
    resources = {row['resource_id']: row for row in data['resources']}
    modes = {row['cutting_resource_id']: row for row in data['modes']}
    for operation in data['operations']:
        code = operation['operation_id']
        setup = operation.get('blind_setup')
        station_ids = _links(operation['machine_ids'])
        if (not isinstance(setup, dict) or not station_ids or len(set(station_ids)) != len(station_ids)
                or not all(station in machines for station in station_ids)):
            raise ValueError(f'{code}: в учебном цехе нужны установ и известные рабочие места')
        _check_setup(code, setup)
        step_ids = _links(operation['transition_ids'])
        if not step_ids or len(set(step_ids)) != len(step_ids):
            raise ValueError(f'{code}: нужны неповторяющиеся переходы обработки')
        if setup['entry_side'] == 'inclined' and (not transitions.get(step_ids[0], {}).get('prepare_entry') or len(step_ids) < 2):
            raise ValueError(f'{code}: перед наклонным отверстием нужна обработка входной поверхности')
        for step_id in step_ids:
            step = transitions.get(step_id)
            if not step or step['operation_id'] != code:
                raise ValueError(f'{code}: переход {step_id} не подтверждён в учебном A05_03')
            fixture = resources.get(setup['fixture_id'])
            holder = resources.get(setup['holder_id'])
            tool = resources.get(step['tool_id'])
            mode = modes.get(step['cutting_resource_id'])
            if (not fixture or fixture['category'] != 'Приспособление'
                    or fixture['resource_id'] not in _links(step['fixture_ids'])
                    or not holder or holder['category'] != 'Вспомогательный инструмент'
                    or not tool or tool['category'] != 'Режущий инструмент'
                    or tool.get('flat_bottom') is not True
                    or not mode or mode['tool_id'] != tool['resource_id']):
                raise ValueError(f'{step_id}: проверьте приспособление, оправку, фрезу и режим по учебному A06')
            if not all(set(station_ids) <= set(_links(row['machine_ids'])) for row in (fixture, holder, tool, mode)):
                raise ValueError(f'{step_id}: учебная оснастка и режим должны быть совместимы со станками операции')
        for station in station_ids:
            machine = machines[station]
            machine['operation_ids'] = '|'.join([*_links(machine['operation_ids']), code])
    return combined


def _finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _check_setup(code, setup):
    required = {'entry_side', 'axis_signs', 'fixed_axis', 'tilt_range_deg', 'stock_margin_mm',
                'positioning_error_mm', 'angle_error_deg', 'tool_clearance_mm', 'radial_clearance_mm',
                'fixture_id', 'holder_id', 'setup'}
    if set(setup) != required:
        raise ValueError(f'{code}: неполное описание учебного установа')
    side = setup['entry_side']
    signs = setup['axis_signs']
    fixed = setup['fixed_axis']
    angles = setup['tilt_range_deg']
    margins = setup['stock_margin_mm']
    if (side not in {'top', 'bottom', 'side', 'inclined'}
            or type(fixed) is not int or fixed not in (0, 1, 2)
            or not isinstance(signs, list) or len(signs) != 3
            or any(type(value) is not int or value not in (-1, 0, 1) for value in signs)
            or not any(signs) or signs[fixed] != 0
            or not isinstance(angles, list) or len(angles) != 2 or not all(map(_finite_number, angles))
            or not 0 <= angles[0] <= angles[1] <= 90
            or not isinstance(margins, list) or len(margins) != 3
            or any(not _finite_number(value) or value <= 0 for value in margins)):
        raise ValueError(f'{code}: некорректны ось, углы или припуск рабочей зоны установа')
    for key in ('positioning_error_mm', 'angle_error_deg', 'tool_clearance_mm', 'radial_clearance_mm'):
        if not _finite_number(setup[key]) or setup[key] <= 0:
            raise ValueError(f'{code}: некорректное значение {key}')
    for key in ('fixture_id', 'holder_id', 'setup'):
        if not isinstance(setup[key], str) or not setup[key].strip():
            raise ValueError(f'{code}: требуется {key}')


def _sign(value):
    return (value > EPS) - (value < -EPS)


def validate_setup(machine, setup, hole, stock_mm):
    axis = hole['axis']
    if hole['side'] != setup['entry_side'] or [_sign(value) for value in axis] != setup['axis_signs']:
        return 'Установ A05 не подтверждает сторону входа и направление оси отверстия'
    angle = hole['axis_angle_deg']
    low, high = setup['tilt_range_deg']
    if not low - EPS <= angle <= high + EPS:
        return f'Угол {angle:.2f}° выходит за пределы установа {low:g}–{high:g}°'
    if sum(value * component for value, component in zip(hole['entry_normal'], axis)) > -1 + EPS:
        return 'Учебный установ рассчитан на вход инструмента по нормали к поверхности'
    if not {'milling', 'xy_interpolation'} <= machine_capabilities(machine):
        return 'Нужна рабочая круговая интерполяция XY'
    fixed = setup['fixed_axis']
    transverse = [float(index == fixed) for index in range(3)]
    rotated_x = [transverse[1] * axis[2] - transverse[2] * axis[1],
                 transverse[2] * axis[0] - transverse[0] * axis[2],
                 transverse[0] * axis[1] - transverse[1] * axis[0]]
    room = [sum(abs(coordinate) * size for coordinate, size in zip(direction, stock_mm)) + extra
            for direction, extra in zip((rotated_x, transverse, axis), setup['stock_margin_mm'])]
    if any(size > float(machine[f'capacity_{coordinate}_mm']) for size, coordinate in zip(room, 'xyz')):
        return 'Переориентированная заготовка с оснасткой превышает рабочую зону A05_01'
    return ''


def validate_cutter(setup, hole, tool, fixture, mode, job):
    if not tool or tool.get('flat_bottom') is not True:
        raise ValueError('Нужна подтверждённая фреза для плоского дна в A06_01')
    if fixture != setup['fixture_id']:
        raise ValueError('Для этого установа нужна указанная оснастка A06_01')
    diameter = float(tool['diameter_mm'])
    reach = float(tool['work_length_mm'])
    if not math.isfinite(diameter) or diameter <= 0 or not math.isfinite(reach) or reach <= 0:
        raise ValueError('В A06_01 нужны положительные рабочие размеры фрезы')
    if (hole['diameter'] - diameter) / 2 < setup['radial_clearance_mm']:
        raise ValueError(f'Радиальный зазор Ø{diameter:g} в отверстии Ø{hole["diameter"]:g} меньше подтверждённого')
    stock_allowance = sum(abs(axis) * (stock - finished)
                          for axis, stock, finished in zip(hole['axis'], job['stock_mm'], job['finished_mm']))
    if reach < hole['depth'] + stock_allowance + setup['tool_clearance_mm']:
        raise ValueError(f'Рабочая длина {reach:g} мм не покрывает глубину, припуск заготовки и запас установа')
    for key in ('n_rpm', 'feed_mm_min', 'ap_mm'):
        limits = mode.get(key + '_range')
        if not limits or not all(math.isfinite(value) and value > 0 for value in limits):
            raise ValueError('В A06_02 нужны положительные диапазоны частоты, подачи и глубины за проход')
    if mode['ap_mm'] > hole['depth']:
        raise ValueError('Глубина за проход из A06_02 превышает глубину глухого отверстия')
