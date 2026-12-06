"""A08/A09 chronological logistic forecast with a constant-prevalence baseline."""

import csv
import math
from collections import defaultdict, deque
from datetime import datetime, timedelta
from statistics import mean, pstdev

HORIZON = timedelta(hours=24)
OBSERVATION_FRESHNESS_HOURS = 3
BOUNDARY = datetime.fromisoformat('2026-11-19T00:00:00+03:00')
FEATURES = ('spindle_load_pct', 'spindle_temp_c', 'vibration_rms_mm_s', 'warning_count',
            'vibration_last_12h', 'warnings_last_12h', 'running')
MACHINES = ('M01', 'M02', 'M03')


def rows(path):
    with open(path, encoding='utf-8-sig', newline='') as source:
        return list(csv.DictReader(source))


def telemetry(path, until):
    grouped = defaultdict(dict)
    if path:
        for row in rows(path):
            stamp = datetime.fromisoformat(row['timestamp'])
            if stamp <= until and row['machine_id'] in MACHINES:
                group = grouped[row['machine_id']]
                if stamp in group:
                    raise ValueError(f'{path}: duplicate timestamp for {row["machine_id"]}/{stamp}')
                group[stamp] = row
    return grouped


def observations(samples):
    trailing = deque()
    for stamp, raw in sorted(samples.items()):
        trailing.append((stamp, raw))
        while trailing[0][0] < stamp - timedelta(hours=12):
            trailing.popleft()
        values = [float(raw[key]) for key in FEATURES[:4]]
        values += [mean(float(r['vibration_rms_mm_s']) for _, r in trailing),
                   sum(float(r['warning_count']) for _, r in trailing), float(raw['state'] == 'RUN')]
        if not all(math.isfinite(x) for x in values):
            raise ValueError('A08/A10_01: обнаружено нечисловое или бесконечное значение признака')
        yield stamp, values, raw


def sigmoid(x):
    return 1 / (1 + math.exp(-min(40, max(-40, x))))


def fit(train):
    samples = [x for x, _ in train]
    centers = [mean(values) for values in zip(*samples)]
    scales = [pstdev(values) or 1.0 for values in zip(*samples)]
    normalize = lambda x: [(value - center) / scale for value, center, scale in zip(x, centers, scales)]
    data = [(normalize(x), y) for x, y in train]
    base = mean(y for _, y in train)
    weights = [0.] * len(centers)
    bias = math.log(base / (1 - base))
    for _ in range(400):
        d_bias = 0.
        gradient = [0.] * len(weights)
        for x, y in data:
            residual = sigmoid(bias + sum(a * b for a, b in zip(weights, x))) - y
            d_bias += residual
            for i, value in enumerate(x):
                gradient[i] += residual * value
        bias -= .18 * d_bias / len(data)
        for i in range(len(weights)):
            weights[i] -= .18 * (gradient[i] / len(data) + .015 * weights[i])
    return (lambda x: sigmoid(bias + sum(a * b for a, b in zip(weights, normalize(x))))), base, {
        'mean': dict(zip(FEATURES, centers)), 'scale': dict(zip(FEATURES, scales)),
        'coefficients': dict(zip(FEATURES, weights)), 'intercept': bias, 'l2': 0.015,
    }


def scores(test, probabilities):
    probabilities = list(probabilities)
    actual = [y for _, y in test]
    positives = [p for p, y in zip(probabilities, actual) if y]
    negatives = [p for p, y in zip(probabilities, actual) if not y]
    auc = (sum((a > b) + 0.5 * (a == b) for a in positives for b in negatives) /
           (len(positives) * len(negatives))) if positives and negatives else None
    return {'brier': mean((p - y) ** 2 for p, y in zip(probabilities, actual)), 'roc_auc': auc}


def analyze(history_path, events_path, moment, later_path=None):
    history = telemetry(history_path, moment)
    later = telemetry(later_path, moment)
    failures = defaultdict(list)
    for row in rows(events_path):
        start = datetime.fromisoformat(row['started_at'])
        if row['event_type'] != 'FAILURE' or start > moment:
            continue
        end = datetime.fromisoformat(row['ended_at']) if row['ended_at'] else None
        machine = row['machine_id']
        event_key = (machine, row.get('event_id') or start.isoformat())
        failures[machine].append((start, end if end is not None and end <= moment else None, event_key))
    train, test = [], []
    train_times, test_times = [], []
    train_failures, test_failures = set(), set()
    coverage = {}
    for machine in MACHINES:
        if not history[machine]:
            raise ValueError(f'A08: нет истории для {machine}')
        coverage[machine] = max(history[machine])
        for stamp, values, _ in observations(history[machine]):
            end = stamp + HORIZON
            if end > coverage[machine] or any(a <= stamp and (b is None or stamp < b) for a, b, _ in failures[machine]):
                continue
            upcoming = {event_key for a, _, event_key in failures[machine] if stamp < a <= end}
            target = int(bool(upcoming))
            if end <= BOUNDARY:
                train.append((values, target))
                train_times.append(stamp)
                train_failures.update(upcoming)
            elif stamp >= BOUNDARY:
                test.append((values, target))
                test_times.append(stamp)
                test_failures.update(upcoming)
    if not train or not test or len({y for _, y in train}) != 2:
        raise ValueError('Недостаточно данных с полным окном 24 ч для обучения и временной проверки')
    predict, base, coefficients = fit(train)
    train_positive = sum(y for _, y in train)
    test_positive = sum(y for _, y in test)
    base_text = f'{base:.2%}'.replace('.', ',')
    risk = {}
    notes = ['A08 и A09 в кейсе синтетические.',
             f'Базовая модель всегда выдаёт {base_text}, долю положительных окон обучения ({train_positive} из {len(train)}).',
             f'Число уникальных отказов из A09, попавших в положительные окна, — {len(train_failures)} в обучении '
             f'и {len(test_failures)} в проверке. Один отказ может соответствовать нескольким соседним окнам.',
             'Меньше Brier лучше, 0 означает точный вероятностный прогноз. ROC AUC оценивает ранжирование, выше лучше.',
             'Накопленная наработка исключена из признаков. Скачок на стыке A08/A10_01 не используется.']
    for machine in MACHINES:
        if later[machine]:
            first = min(later[machine])
            historical = max((t for t in history[machine] if t < first), default=None)
            if historical:
                a = float(history[machine][historical]['operating_hours_h'])
                b = float(later[machine][first]['operating_hours_h'])
                if b < a:
                    notes.append(f'{machine}: разрыв накопленной наработки {a:g} → {b:g} ч на стыке A08/A10_01.')
        combined = {**history[machine], **later[machine]}
        stamp, values, source = list(observations(combined))[-1]
        active = any(a <= moment and (b is None or moment < b) for a, b, _ in failures[machine])
        age = (moment - stamp).total_seconds() / 3600
        estimate = None if active or age > OBSERVATION_FRESHNESS_HOURS else predict(values)
        risk[machine] = {'machine_id': machine, 'risk': estimate, 'observed_at': stamp.isoformat(),
                         'age_hours': age, 'active_failure': active, 'baseline': base,
                         'features': dict(zip(FEATURES, values)), 'observation': source}
    return {'model': 'Логистическая регрессия v1', 'moment': moment.isoformat(), 'horizon_hours': 24,
            'risks': risk, 'features': FEATURES, 'fit': coefficients, 'notes': notes,
            'validation': {'boundary': BOUNDARY.isoformat(), 'coverage': {k: v.isoformat() for k, v in coverage.items()},
                           'train_start': min(train_times).isoformat(), 'train_end': max(train_times).isoformat(),
                           'test_start': min(test_times).isoformat(), 'test_end': max(test_times).isoformat(),
                           'train_count': len(train), 'test_count': len(test), 'train_positive': train_positive,
                           'test_positive': test_positive, 'train_failure_events': len(train_failures),
                           'test_failure_events': len(test_failures), 'baseline_probability': base,
                           'model': scores(test, (predict(x) for x, _ in test)), 'baseline': scores(test, [base] * len(test))}}
