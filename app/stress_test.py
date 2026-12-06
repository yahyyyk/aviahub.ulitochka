"""Recalculate a saved route under deterministic equipment and telemetry scenarios."""

from math import isfinite

from forecast import sigmoid
from planning import analyze as plan
from report_data import for_cards

WORKSHOP_SERVICES = {'OP15', 'OP80'}
PERTURBATIONS = (
    ('temp_delta_c', 'Температура шпинделя', '°C', 45),
    ('vibration_delta', 'СКЗ виброскорости', 'мм/с', 10),
    ('extra_warnings', 'Предупреждения', 'шт.', 10),
)


def analyze(result, geometry_data, norms_data, forecast_data, catalogs, *, telemetry=None):
    """Apply hypothetical conditions in memory, without changing the saved route or fit."""
    cards = result['cards']
    machining = [card for card in cards if card['code'] not in WORKSHOP_SERVICES]
    assigned = list(dict.fromkeys(card['machine'] for card in machining if card['machine']))
    services = list(dict.fromkeys(card['machine'] for card in cards if card['code'] in WORKSHOP_SERVICES and card['machine']))
    reserves = sorted({machine for card in machining for machine in card['candidates']} - set(assigned))
    scenarios = [
        evaluate(result, geometry_data, norms_data, forecast_data, catalogs, f'without-{machine}',
                 f'{machine} недоступен', [machine])
        for machine in assigned + services
    ]
    unavailable = sorted(assigned + reserves)
    if len(unavailable) > 1:
        scenarios.append(evaluate(result, geometry_data, norms_data, forecast_data, catalogs, 'without-reserve',
                                  'Без резерва обработки', unavailable))
    if telemetry is not None:
        stress_forecast, stress_readings = perturb(forecast_data, telemetry)
        scenarios.append(evaluate(result, geometry_data, norms_data, stress_forecast, catalogs, 'telemetry',
                                  f'{stress_readings["machine_id"]}: изменение показаний', [],
                                  telemetry=stress_readings))
    return {'state': state(cards, result['stop']), 'stop': result['stop'], 'scenarios': scenarios}


def evaluate(result, geometry, norms, forecast, catalogs, ident, label, excluded, *, telemetry=None):
    from main import compare_runs

    availability = {row['machine_id']: dict(row) for row in result['availability']}
    availability.update({machine: {'machine_id': machine, 'available': 'no', 'scenario': 'STRESS',
                                   'note': 'Условие стресс-теста'} for machine in excluded})
    effective = list(availability.values())
    route, transitions = plan(result['job'], geometry, forecast, catalogs, effective, norms)
    cards = for_cards(route, transitions, geometry)
    current = {'cards': cards, 'availability': effective, 'stop': route['stop']}
    comparison = compare_runs(result, current)
    by_key = {card['key']: card for card in result['cards']}
    changed = [card for card in cards if card['key'] in by_key and card['code'] not in WORKSHOP_SERVICES
               and (card['machine'], card['status']) != (by_key[card['key']]['machine'], by_key[card['key']]['status'])]
    stop = next((operation_details(card) for card in cards if card['status'] == 'blocked'), None)
    return {'id': ident, 'label': label, 'state': state(cards, route['stop']), 'stop': route['stop'],
            'excluded': excluded, 'affected': len(changed), 'changes': comparison['changes'],
            'reviews': [operation_details(card) for card in cards if card['status'] == 'review'],
            'stop_operation': stop, 'telemetry': telemetry}


def operation_details(card):
    return {key: card[key] for key in ('number', 'code', 'name', 'machine', 'reason', 'rejections', 'candidates')}


def state(cards, stop):
    if stop:
        return 'blocked'
    if any(card['status'] == 'review' for card in cards):
        return 'review'
    return 'ready'


def perturb(forecast, settings):
    machine = settings.get('machine_id')
    risk_row = forecast['risks'].get(machine)
    if not risk_row or risk_row['risk'] is None:
        raise ValueError('Для сценария выберите станок со свежим прогнозом риска.')
    changes = {name: adjustment(settings.get(name, 0), title, unit, maximum)
               for name, title, unit, maximum in PERTURBATIONS}
    if not changes['extra_warnings'].is_integer():
        raise ValueError('Укажите целое число дополнительных предупреждений.')
    changes['extra_warnings'] = int(changes['extra_warnings'])

    features = dict(risk_row['features'])
    keys = ('spindle_temp_c', 'vibration_rms_mm_s', 'warning_count')
    readings = []
    for (name, title, unit, _), key in zip(PERTURBATIONS, keys):
        value = features[key]
        features[key] = value + changes[name]
        readings.append({'label': title, 'unit': unit, 'before': value, 'after': features[key]})
    # A uniform vibration increase over the observed 12 hours shifts its mean by the same amount.
    # All extra warnings are placed at the last observation, so both count and sum change once.
    features['vibration_last_12h'] += changes['vibration_delta']
    features['warnings_last_12h'] += changes['extra_warnings']

    fit = forecast['fit']
    log_odds = fit['intercept'] + sum(fit['coefficients'][key] * ((features[key] - fit['mean'][key]) / fit['scale'][key])
                                    for key in forecast['features'])
    probability = sigmoid(log_odds)
    observation = {**risk_row['observation'], **{key: features[key] for key in keys}}
    changed = {**risk_row, 'risk': probability, 'features': features, 'observation': observation}
    return {**forecast, 'risks': {**forecast['risks'], machine: changed}}, {
        'machine_id': machine, 'risk_before': risk_row['risk'], 'risk_after': probability,
        'observed_at': risk_row['observed_at'], 'readings': readings, **changes,
    }


def adjustment(raw, label, unit, maximum):
    value_text = str(raw if raw is not None else '').strip().replace(',', '.')
    try:
        value = float(value_text or '0')
        if isfinite(value) and 0 <= value <= maximum:
            return value
    except ValueError:
        pass
    raise ValueError(f'{label}. Введите добавку от 0 до {maximum} {unit}')
