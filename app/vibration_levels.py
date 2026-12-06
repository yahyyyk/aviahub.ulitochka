"""Resolve a selected reference scale for measured RMS vibration velocity."""

from math import isfinite
from urllib.parse import urlencode

from vibration import number


# ГОСТ Р 72040.1-2025, table 3: example boundaries B/C and C/D in mm/s RMS.
PROFILES = {'spindle-low': (1.1, 1.8), 'spindle-high': (1.4, 2.8)}
LEVEL_LABELS = {
    'normal': 'Норма', 'elevated': 'Повышенная', 'critical': 'Критическая',
    'task_a': 'A · Хорошее', 'task_b': 'B · Допустимое',
    'task_c': 'C · Повышенное', 'task_d': 'D · Критическое',
}
TASK_PROFILE = 'task'


def resolve_scale(fields, band_hz):
    profile = fields.get('scale', '')
    if not profile:
        return None
    if profile == TASK_PROFILE:
        # Examples for the case from slide 6 of the vibration assignment.
        return dict(profile=profile, normal=1.1, warning=2.8, critical=7.1)
    if profile in PROFILES:
        if fields.get('confirmed') != '1':
            raise ValueError('Подтвердите условия измерений для применения ориентиров ГОСТ.')
        if tuple(band_hz) != (10, 5000):
            raise ValueError('Для ориентиров ГОСТ пересчитайте запись в полосе 10–5000 Гц.')
        warning, critical = PROFILES[profile]
    elif profile == 'custom':
        warning = number(fields.get('warning', ''), 'Порог повышенной вибрации')
        critical = number(fields.get('critical', ''), 'Порог критической вибрации')
        if warning is None or critical is None or warning >= critical:
            raise ValueError('Введите два порога. Критический должен быть выше повышенного.')
    else:
        raise ValueError('Выберите шкалу из списка.')
    return dict(profile=profile, warning=warning, critical=critical)


def rms_intervals(scale):
    """Return display labels and half-open RMS intervals in ascending order."""
    if not scale:
        return []
    if scale['profile'] == TASK_PROFILE:
        keys = ('task_a', 'task_b', 'task_c', 'task_d')
        limits = (0, scale['normal'], scale['warning'], scale['critical'], None)
    else:
        keys = ('normal', 'elevated', 'critical')
        limits = (0, scale['warning'], scale['critical'], None)
    return [(key, LEVEL_LABELS[key], start, end) for key, start, end in zip(keys, limits, limits[1:])]


def rms_level(rms, scale):
    if rms is None or not isfinite(rms) or rms < 0:
        return None
    return next((key for key, _, _, end in rms_intervals(scale) if end is None or rms < end), None)


def scale_query(scale):
    if not scale:
        return '?scale='
    fields = {'scale': scale['profile']}
    if scale['profile'] == 'custom':
        fields.update(warning=scale['warning'], critical=scale['critical'])
    elif scale['profile'] in PROFILES:
        fields['confirmed'] = '1'
    return '?' + urlencode(fields)
