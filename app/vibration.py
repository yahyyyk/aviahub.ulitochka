"""Convert calibrated DiSco recordings to vibration velocity and window statistics."""

from array import array
from math import ceil, cos, isfinite, pi, sin, sqrt

from vibration_dat import read_dat


# Candidates from DiSco cursor times and the original recordings' timebases.
# For code 46 the candidate also matches the known tooth-passing frequency.
PERIOD_CANDIDATES_US = {46: 90, 52: 30, 53: 20}


def number(raw, label, default=None):
    if not raw.strip():
        return default
    try:
        value = float(raw.replace(',', '.'))
    except ValueError:
        raise ValueError(f'{label} — введите число.') from None
    if not isfinite(value) or value <= 0:
        raise ValueError(f'{label} — нужно положительное конечное число.')
    return value


def analyze(path, filename, params):
    period = number(params.get('period', ''), 'Период отсчёта')
    low = number(params.get('low', ''), 'Нижняя частота', 10)
    high = number(params.get('high', ''), 'Верхняя частота', 5000)
    window = number(params.get('window', ''), 'Длина окна', 1)
    sensitivities = {name: number(params.get(f'sensitivity_{name.lower()}', ''), f'Чувствительность {name}')
                     for name in ('A', 'B')}
    if low >= high:
        raise ValueError('Нижняя частота должна быть меньше верхней.')

    recording = read_dat(path, sample_period_us=period)
    rate = recording.sample_rate_hz
    if rate and not isfinite(recording.sample_count / rate):
        raise ValueError('Период отсчёта слишком велик для этой записи.')
    edge_trim = window_samples = 0
    if rate and any(sensitivities[name] is not None for name in recording.channels):
        if high >= rate / 2:
            raise ValueError(f'Верхняя частота должна быть ниже половины частоты отсчётов ({rate / 2:g} Гц).')
        edge_periods = 3 * (rate / low)
        if edge_periods > (recording.sample_count - 1) // 2:
            raise ValueError('Запись слишком короткая для фильтра. Уточните полосу или период отсчёта.')
        edge_trim = ceil(edge_periods)
        usable = recording.sample_count - 2 * edge_trim
        window_samples = max(1, round(min(window, usable / rate) * rate))
        if ceil(usable / window_samples) > 10_000:
            raise ValueError('Увеличьте длину окна. На одну запись допускается до 10 000 окон.')

    channels = {}
    for name, voltage in recording.channels.items():
        summary, preview, baseline = summarize_voltage(voltage)
        sensitivity = sensitivities[name]
        metrics, windows = None, []
        if rate and sensitivity is not None:
            velocity = integrate(voltage, baseline, rate, sensitivity, low, high, edge_trim)
            metrics, windows = velocity_metrics(velocity, rate, window, window_samples, edge_trim)
        channels[name] = dict(voltage=summary, preview=preview, sensitivity=sensitivity, metrics=metrics, windows=windows)
    return dict(filename=filename, sample_count=recording.sample_count, sample_rate_hz=rate,
                timebase_code=recording.timebase_code, sample_period_us=recording.sample_period_us,
                sample_period_source='manual' if period is not None else 'header' if rate else None,
                suggested_period_us=None if rate else PERIOD_CANDIDATES_US.get(recording.timebase_code),
                band_hz=[low, high], window_s=window, edge_trim_s=edge_trim / rate if edge_trim else None,
                channels=channels)


def summarize_voltage(samples):
    stride = ceil(len(samples) / 420)
    preview = []
    power = total = peak = 0.0
    origin = samples[0]
    for start in range(0, len(samples), stride):
        end = min(start + stride, len(samples))
        minimum = maximum = samples[start]
        min_index = max_index = start
        for index in range(start, end):
            value = samples[index]
            total += value - origin
            power += value * value
            if value < minimum:
                minimum, min_index = value, index
            if value > maximum:
                maximum, max_index = value, index
        peak = max(peak, abs(minimum), abs(maximum))
        preview.extend(sorted({(min_index, minimum), (max_index, maximum)}))
    if not isfinite(power) or not isfinite(total):
        raise ValueError('Исходные значения напряжения вне числового диапазона расчёта.')
    return dict(rms=sqrt(power / len(samples)), peak=peak), preview, origin + total / len(samples)


def butterworth(cutoff, rate, highpass):
    angle = pi * cutoff / rate
    sine, cosine = sin(angle), cos(angle)
    alpha = sqrt(2) * sine * cosine
    scale = 1 + alpha
    middle = 1 - 2 * sine * sine
    if highpass:
        outer = cosine * cosine / scale
        inner = -2 * outer
    else:
        outer = sine * sine / scale
        inner = 2 * outer
    return outer, inner, -2 * middle / scale, (1 - alpha) / scale


def filter_pass(data, indices, first, coeffs, highpass):
    outer, inner, feedback_a, feedback_b = coeffs
    baseline = data[first]
    offset = 0.0 if highpass else baseline
    state_a = state_b = 0.0
    for index in indices:
        value = data[index] - baseline
        output = outer * value + state_a
        state_a = inner * value - feedback_a * output + state_b
        state_b = outer * value - feedback_b * output
        data[index] = output + offset


def integrate(samples, baseline, rate, sensitivity, low, high, padding):
    # Trapezoidal integration. 1 V = 1000 mV and 1 m/s = 1000 mm/s.
    factor = 500_000 / rate / sensitivity
    count = len(samples)
    data = array('d', [0.0]) * (count + 2 * padding)
    previous = samples[0] - baseline
    velocity = 0.0
    for index in range(1, count):
        value = samples[index] - baseline
        velocity += (previous + value) * factor
        data[index + padding] = velocity
        previous = value
    # Odd reflection reduces the filter transient at the beginning and end.
    last = padding + count - 1
    for distance in range(1, padding + 1):
        data[padding - distance] = -data[padding + distance]
        data[last + distance] = 2 * velocity - data[last - distance]
    for cutoff, highpass in ((low, True), (high, False)):
        coeffs = butterworth(cutoff, rate, highpass)
        filter_pass(data, range(len(data)), 0, coeffs, highpass)
        filter_pass(data, range(len(data) - 1, -1, -1), len(data) - 1, coeffs, highpass)
    # Omit the same number of real samples at each edge to keep filter transients out of the peaks.
    return data[2 * padding:count]


def statistics(power, peak, count):
    if not isfinite(power):
        raise ValueError('Виброскорость вне числового диапазона. Проверьте период и калибровку.')
    rms = sqrt(power / count)
    return dict(rms=rms, peak=peak, crest=peak / rms if rms else None)


def velocity_metrics(velocity, rate, window_s, length, offset):
    windows = []
    total = peak = 0.0
    for start in range(0, len(velocity), length):
        end = min(start + length, len(velocity))
        samples = velocity[start:end]
        power = sum(value * value for value in samples)
        maximum = max(map(abs, samples))
        total += power
        peak = max(peak, maximum)
        windows.append(dict(start_s=(offset + start) / rate, end_s=(offset + end) / rate,
                            partial=(end - start < window_s * rate - 0.5),
                            **statistics(power, maximum, end - start)))
    return statistics(total, peak, len(velocity)), windows
