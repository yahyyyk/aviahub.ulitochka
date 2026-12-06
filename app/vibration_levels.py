"""Resolve a selected reference scale for measured RMS vibration velocity."""

from math import isfinite
from urllib.parse import urlencode

from vibration import number


# ГОСТ Р 72040.1-2025, table 3: example boundaries B/C and C/D in mm/s RMS.
PROFILES = {'spindle-low': (1.1, 1.8), 'spindle-high': (1.4, 2.8)}
LEVEL_LABELS = {'normal': 'Норма', 'elevated': 'Повышенная', 'critical': 'Критическая'}


def resolve_scale(fields, band_hz):
    profile = fields.get('scale', '')
    if not profile:
        return None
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


def rms_level(rms, scale):
    if not scale or rms is None or not isfinite(rms) or rms < 0:
        return None
    if rms >= scale['critical']:
        return 'critical'
    return 'elevated' if rms >= scale['warning'] else 'normal'


def scale_query(scale):
    if not scale:
        return ''
    fields = {'scale': scale['profile']}
    if scale['profile'] == 'custom':
        fields.update(warning=scale['warning'], critical=scale['critical'])
    else:
        fields['confirmed'] = '1'
    return '?' + urlencode(fields)
