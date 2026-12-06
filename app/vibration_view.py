"""Render the local DiSco DAT upload and vibration analysis results."""

import json
from collections import Counter
from pathlib import Path
from urllib.parse import quote

from vibration import CREST_ATTENTION_THRESHOLD, analyze_windows
from vibration_levels import LEVEL_LABELS, rms_level, scale_query
from views import button, e, file_field, page, table


CHARTS = Path(__file__).with_name('vibration_charts.js').read_text(encoding='utf-8')

GOST_URL = 'https://protect.gost.ru/gost/details/198d8ee4-868e-4473-b891-125e0537b73f'
SCALE_LABELS = {
    'spindle-low': 'ГОСТ · встроенный шпиндель до 5 кВт включительно',
    'spindle-high': 'ГОСТ · встроенный шпиндель свыше 5 кВт',
    'custom': 'Пороги вручную',
}
ZONE_STYLE = {
    'normal': ('#19734e', '#e5f3ea'),
    'elevated': ('#815800', '#fff1cd'),
    'critical': ('#a43232', '#fae9e5'),
}

STYLE = '''<style>
.vib-page { margin-top: 0; --vib-danger: #982f28; }
.vib-pane { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; }
.vib-pane > .panel-heading { margin-bottom: 0; }
.vib-input-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.vib-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(88px, 100%), 1fr)); gap: 9px; }
.vib-field { display: grid; align-content: start; gap: 5px; font-size: 14px; font-weight: 600; min-width: 0; }
.vib-field input { width: 100%; min-width: 0; min-height: 43px; padding: 8px 10px; border: 1px solid var(--line); border-radius: var(--radius-control); background: var(--surface); color: var(--ink); font: inherit; }
.vib-field .fine { font-weight: 400; }
.vib-section { border: 0; padding: 0; margin: 0; min-width: 0; }
.vib-section legend { font-size: 14px; font-weight: 600; padding: 0; margin-bottom: 5px; }
.vib-section > p { margin-top: 7px; }
.vib-settings { border-top: 1px solid var(--line); padding-top: 14px; }
.vib-settings[open] summary { margin-bottom: 12px; }
.vib-actions [data-error=true] { color: var(--vib-danger); overflow-wrap: anywhere; }
.vib-filename { margin-top: 4px; overflow-wrap: anywhere; }
.vib-context { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: start; gap: 12px; }
.vib-context p { margin-top: 4px; }
.vib-summary { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(145px, 100%), 1fr)); gap: 12px; margin: 0; }
.vib-summary > div { min-width: 0; padding: 12px 14px; border-radius: var(--radius-control); background: var(--wash); }
.vib-summary dt { color: var(--muted); font-size: 13px; }
.vib-summary dd { margin: 3px 0 0; font-size: 16px; font-weight: 700; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.vib-summary .vib-figures-alert { background: var(--red-bg); }
.vib-figures-alert dd { color: var(--vib-danger); }
.vib-summary .vib-number { font-size: clamp(20px, 2.4vw, 29px); line-height: 1.21; }
.vib-summary .vib-range { margin-top: 4px; color: var(--muted); font-size: 12px; font-weight: 500; }
.vib-charts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.vib-plot { display: grid; grid-template-rows: auto 1fr auto; min-width: 0; margin: 0; padding: 14px; border: 1px solid var(--line); border-radius: var(--radius-control); background: var(--wash); }
.vib-plot canvas { display: block; width: 100%; height: clamp(160px, 21vw, 228px); }
.vib-plot canvas[tabindex] { cursor: crosshair; }
.vib-plot canvas:focus-visible { outline: 2px solid var(--sea); outline-offset: 3px; border-radius: 4px; }
.vib-plot-heading { display: grid; justify-items: start; align-content: start; gap: 4px; margin-bottom: 5px; }
.vib-plot-heading h3 { font-weight: 700; }
.vib-plot-legend { display: flex; flex-wrap: wrap; gap: 4px 12px; margin: 0; padding: 0; list-style: none; }
.vib-plot-legend li { display: inline-flex; gap: 5px; align-items: center; }
.vib-plot-legend li::before { content: ''; width: 12px; border-top: 2px solid var(--series-color); }
.vib-plot-legend .vib-over::before { width: 0; height: 0; border: solid transparent; border-width: 0 5px 8px; border-bottom-color: var(--vib-danger); }
.vib-channel details[open] > summary { margin-bottom: 10px; }
.vib-window-table { min-width: 525px; font-variant-numeric: tabular-nums; }
.vib-window-table td:has(.vib-cell-above) { color: var(--vib-danger); background: var(--red-bg); }
.vib-window-table .vib-over { margin-left: 5px; font-size: 12px; white-space: nowrap; }
.vib-window-choice { background: none; border: 0; border-radius: 4px; padding: 1px 5px; color: var(--sea); font: inherit; font-weight: 700; white-space: nowrap; text-decoration: underline; text-underline-offset: 3px; cursor: pointer; }
.vib-window-choice:is([aria-pressed=true], [data-vib-active]) { background: var(--mint-soft); }
.vib-plot-reading { display: block; min-height: 2.9em; overflow-wrap: anywhere; }
.vib-findings { display: grid; gap: 8px; padding: 12px 14px; background: var(--wash); border-radius: var(--radius-control); }
.vib-findings p { color: var(--muted); }
.vib-findings ul { display: flex; flex-wrap: wrap; gap: 6px 12px; padding-left: 17px; margin: 4px 0 0; }
.vib-findings ul li { margin-right: 12px; }
.vib-findings ul li::marker { color: var(--vib-danger); }
.vib-method { border-top: 1px solid var(--line); padding-top: 12px; }
.vib-method p + p { margin-top: 7px; }
.vib-scale { display: grid; gap: 10px; }
.vib-scale form { display: grid; gap: 12px; margin-top: 12px; }
.vib-scale form .button { justify-self: start; }
.vib-scale .vib-fields { max-width: 470px; }
.vib-zone-info { display: flex; flex-wrap: wrap; gap: 5px 16px; padding: 0; margin: 0; list-style: none; }
.vib-zone-info li, .vib-zone { display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 3px 6px; font-size: 13px; }
.vib-zone::before { content: ''; display: inline-block; flex: 0 0 7px; height: 7px; align-self: center; border-radius: 50%; background: var(--vib-level-ink); }
.vib-zone-info .vib-zone { font-weight: 650; color: var(--vib-level-ink); }
:is([data-rms-zone=normal], td:has([data-rms-zone=normal])) { --vib-level-ink: #19734e; --vib-level-bg: #e5f3ea; }
:is([data-rms-zone=elevated], td:has([data-rms-zone=elevated])) { --vib-level-ink: #815800; --vib-level-bg: #fff1cd; }
:is([data-rms-zone=critical], td:has([data-rms-zone=critical])) { --vib-level-ink: #a43232; --vib-level-bg: #fae9e5; }
.vib-window-table td:has([data-rms-zone]), .vib-summary div[data-rms-zone] { background: var(--vib-level-bg); }
.vib-window-table [data-rms-zone], .vib-summary div[data-rms-zone] .vib-number { color: var(--vib-level-ink); }
.vib-scale-error { color: var(--vib-danger); }
.vib-scale form label:has(input[type=checkbox]) { display: flex; align-items: start; gap: 8px; }
.vib-scale form input[type=checkbox] { margin-top: 5px; }
@media (max-width: 720px) { .vib-context, .vib-charts { grid-template-columns: minmax(0, 1fr); } .vib-context .actions { justify-self: start; } }
@media (max-width: 520px) { .vib-input-grid { grid-template-columns: minmax(0, 1fr); } .vib-plot { padding: 10px; } }
</style>'''


SCRIPT = '''<script>
(() => {
  const scaleForm = document.querySelector('[data-scale-form]');
  if (scaleForm) {
    const select = scaleForm.elements.namedItem('scale');
    function showOptions() {
      scaleForm.querySelector('[data-custom-scale]').hidden = select.value !== 'custom';
      scaleForm.querySelector('[data-gost-scale]').hidden = !select.value.startsWith('spindle-');
    }
    select.addEventListener('change', showOptions);
    window.addEventListener('pageshow', showOptions);
    showOptions();
  }
  const form = document.getElementById('vib-upload');
  const submit = form.querySelector('[type=submit]');
  const feedback = form.querySelector('[data-vib-feedback]');
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled) return;
    const file = form.elements.namedItem('dat').files[0];
    if (!file) return;
    const params = new URLSearchParams({filename: file.name});
    if (form.dataset.route) params.set('route', form.dataset.route);
    for (const name of ['period', 'sensitivity_a', 'sensitivity_b', 'low', 'high', 'window']) {
      const value = form.elements.namedItem(name).value;
      if (value) params.set(name, value);
    }
    submit.disabled = true;
    submit.setAttribute('aria-busy', 'true');
    feedback.dataset.error = 'false';
    feedback.textContent = 'Читаем запись и рассчитываем показатели…';
    try {
      const response = await fetch('/vibration?' + params, {
        method: 'POST',
        headers: {'Content-Type': 'application/octet-stream', 'X-Vibration-Token': form.dataset.token},
        body: file,
      });
      const result = await response.json();
      if (!response.ok || !result.url) throw new Error(result.error || 'Расчёт не выполнен.');
      location.assign(result.url);
    } catch (error) {
      feedback.dataset.error = 'true';
      feedback.textContent = error instanceof SyntaxError ? 'Сервер не вернул результат расчёта.' : error.message;
      submit.disabled = false;
      submit.removeAttribute('aria-busy');
    }
  });
  window.addEventListener('pageshow', event => {
    if (event.persisted) {
      submit.disabled = false;
      submit.removeAttribute('aria-busy');
      feedback.textContent = '';
    }
  });

})();
</script>'''


def number(value, digits=8):
    if value is None:
        return '—'
    formatted = f'{value:,}' if isinstance(value, int) else f'{value:,.{digits}g}'
    return formatted.replace(',', '\u202f').replace('.', ',')


def figures(items):
    cells = ''.join(f'<div><dt>{e(label)}</dt><dd>{e(value)}</dd></div>' for label, value in items)
    return f'<dl class="vib-summary">{cells}</dl>'


def upload(token, result, route):
    heading, title = ('h2', 'Загрузить запись') if result else ('h1', 'Анализ вибраций')
    saved = result or {}
    low, high = saved.get('band_hz', (10, 5000))
    window = saved.get('window_s', 1)
    sensors = ''.join(
        f'''<label class="vib-field">Канал {name}
<input type="number" name="sensitivity_{name.lower()}" min="0" step="any"></label>''' for name in ('A', 'B')
    )
    field = file_field('vib-dat', 'dat', 'Запись DiSco', '.dat', 'DAT', required=True)
    return f'''<section class="panel vib-pane" id="vib-input" aria-labelledby="vib-input-title">
<div class="panel-heading"><div><{heading} id="vib-input-title">{title}</{heading}>
<p>Загрузите DAT, чтобы посмотреть сигнал. Укажите чувствительность для расчёта виброскорости.</p></div></div>
<form class="vib-pane" id="vib-upload" action="/vibration" method="post" data-token="{e(token)}" data-route="{e(route or '')}">
{field}
<div class="vib-input-grid">
<fieldset class="vib-section"><legend>Чувствительность, мВ/(м/с²)</legend>
<div class="vib-fields">{sensors}</div>
<p class="fine">Укажите значение для всей измерительной цепи.</p></fieldset>
<label class="vib-field">Период дискретизации, мкс
<input type="number" name="period" min="0" step="any" placeholder="Из заголовка DAT">
<span class="fine">Введите вручную, если период известен по настройкам записи.</span></label>
</div>
<details class="vib-settings"><summary>Полоса и размер окна</summary>
<fieldset class="vib-section" aria-label="Полоса и размер окна"><div class="vib-fields">
<label class="vib-field">От, Гц<input type="number" name="low" min="0" step="any" value="{e(low)}" required></label>
<label class="vib-field">До, Гц<input type="number" name="high" min="0" step="any" value="{e(high)}" required></label>
<label class="vib-field">Окно, с<input type="number" name="window" min="0" step="any" value="{e(window)}" required></label>
</div></fieldset></details>
<div class="actions vib-actions"><button class="button primary" type="submit">Разобрать запись</button><span class="fine" data-vib-feedback role="status"></span></div>
<noscript><p class="fine">Для загрузки DAT нужен JavaScript.</p></noscript>
</form></section>'''


def plot(title, accessible_label, series, *, unit, x_limits, rate=None, windows=False, threshold=None,
         bands=(), envelope=False, zones=()):
    payload = json.dumps(dict(series=series, rate=rate, xLimits=x_limits, windows=windows,
                              threshold=threshold, bands=bands, unit=unit, envelope=envelope, zones=zones),
                         separators=(',', ':'), allow_nan=False).replace('<', '\\u003c')
    items = ''.join(f'<li style="--series-color:{e(line["color"])}">{e(line["label"])}</li>' for line in series)
    if threshold is not None:
        items += f'<li class="vib-over">Выше {e(number(threshold))}</li>'
    legend = f'<ul class="vib-plot-legend fine">{items}</ul>'
    axis = 'Время, с' if rate or windows else 'Номер отсчёта'
    keyboard = ' tabindex="0"' if windows else ''
    result = ('<output class="vib-plot-reading fine" aria-live="off">Выберите окно на графике или в таблице.</output>'
              if windows else '<p class="fine">Диапазон напряжения по группам отсчётов</p>')
    return f'''<figure class="vib-plot"><div class="vib-plot-heading"><h3>{e(title)}</h3>{legend}</div>
<canvas role="img" aria-label="{e(accessible_label)}"{keyboard}></canvas>
<figcaption><span class="fine">{axis}</span>{result}</figcaption>
<script type="application/json">{payload}</script></figure>'''


def preview(name, points, sample_rate, sample_count):
    if not points or not sample_count:
        return ''
    # Each stored group contains its minimum and maximum, or a single point for a constant group.
    stride = (sample_count + 419) // 420
    groups = {}
    for index, value in points:
        groups.setdefault(index // stride, []).append(value)
    ranges = [(min(group * stride + stride / 2, sample_count - 1), min(values), max(values))
              for group, values in sorted(groups.items())]
    series = [dict(label='Минимум', color='#356dac', points=[[x, low] for x, low, _ in ranges]),
              dict(label='Максимум', color='#187568', points=[[x, high] for x, _, high in ranges])]
    return plot('Напряжение, В', f'Минимум и максимум напряжения, канал {name}', series,
                unit='В', rate=sample_rate, x_limits=[0, sample_count - 1], envelope=True)


def levels(scale):
    if not scale:
        return []
    limits = (0, scale['warning'], scale['critical'], None)
    return [dict(key=key, label=LEVEL_LABELS[key], min=lower, max=upper, color=color, fill=fill)
            for (key, (color, fill)), lower, upper in zip(ZONE_STYLE.items(), limits, limits[1:])]


def window_charts(name, rows, analysis, scale):
    limits = [analysis['interval_start_s'], analysis['interval_end_s']]

    def line(key, label, color):
        points = []
        for index, row in enumerate(rows, start=1):
            point = [(row['start_s'] + row['end_s']) / 2, row[key], row['partial'], index]
            if key == 'rms' and scale:
                point.append(rms_level(row['rms'], scale))
            points.append(point)
        return dict(label=label, color=color, points=points)

    velocity = plot('Виброскорость по окнам, мм/с', f'СКЗ и пик виброскорости, канал {name}',
                    [line('rms', 'СКЗ', '#167361'), line('peak', 'Пик', '#376baa')],
                    unit='мм/с', x_limits=limits, windows=True, zones=levels(scale))
    crest = plot('Пик-фактор по окнам', f'Пик-фактор по окнам, канал {name}',
                 [line('crest', 'Пик-фактор', '#75549e')], unit='', x_limits=limits, windows=True,
                 threshold=analysis['crest_threshold'], bands=analysis['above_threshold_runs'])
    return f'<div class="vib-charts">{velocity}{crest}</div>'


def interval(window):
    start, end = window['start_s'], window['end_s']
    rounded_start, rounded_end = round(start, 3), round(end, 3)
    if rounded_start == rounded_end:
        rounded_start, rounded_end = start, end
    return f'{number(rounded_start)}–{number(rounded_end)} с'


def window_table(rows, analysis, scale):
    headers = ('Окно', 'Начало, с', 'Конец, с', 'СКЗ, мм/с', 'Пик, мм/с', 'Пик-фактор', 'Тип окна')
    marked = {window['index'] for window in analysis['above_threshold']}
    values = []
    for index, row in enumerate(rows, start=1):
        choice = f'<button type="button" class="vib-window-choice" data-vib-window="{index}" aria-label="Выбрать окно {index} на графиках">{index}</button>'
        crest = e(number(row['crest']))
        if index in marked:
            crest = f'<strong class="vib-cell-above">{crest} <span class="vib-over">выше {analysis["crest_threshold"]}</span></strong>'
        rms = e(number(row['rms']))
        zone = rms_level(row['rms'], scale)
        if zone:
            rms = f'<span class="vib-zone" data-rms-zone="{zone}"><b>{rms}</b> {LEVEL_LABELS[zone]}</span>'
        values.append([choice, e(number(row['start_s'])), e(number(row['end_s'])), rms, e(number(row['peak'])),
                       crest, 'Неполное' if row['partial'] else 'Полное'])
    return f'<details><summary>Таблица по окнам ({e(number(len(rows)))})</summary>{table(headers, values, "vib-window-table")}</details>'


def highlight(label, value, detail, *, alert=False, zone=None):
    if zone:
        style = f' data-rms-zone="{zone}"'
    else:
        style = ' class="vib-figures-alert"' if alert else ''
    return f'<div{style}><dt>{e(label)}</dt><dd class="vib-number">{e(value)}</dd><dd class="vib-range">{e(detail)}</dd></div>'


def maximum(analysis, label, window_key, value_key, unit='', scale=None):
    window = analysis[window_key]
    if window is None:
        return highlight(label, '—', 'Нет значения')
    value = f'{number(window[value_key], 5)}{unit}'
    zone = rms_level(window['rms'], scale) if value_key == 'rms' else None
    detail = ' · '.join(filter(None, (LEVEL_LABELS.get(zone), interval(window))))
    if window['partial']:
        detail += ' · неполное окно'
    return highlight(label, value, detail,
                     alert=value_key == 'crest' and window['crest'] > analysis['crest_threshold'], zone=zone)


def findings(analysis, scale):
    threshold = analysis['crest_threshold']
    count = analysis['above_threshold_count']
    valid = analysis['valid_crest_count']
    share = analysis['above_threshold_share']
    marked = highlight(f'Окна с пик-фактором выше {threshold}', f'{count} из {valid}' if valid else '—',
                       f'{number(round(share * 100, 1))}% окон с рассчитанным пик-фактором' if valid
                       else 'Пик-фактор не определён', alert=count > 0)
    metrics = [
        marked,
        maximum(analysis, 'Наибольший пик-фактор', 'max_crest', 'crest'),
        maximum(analysis, 'Наибольшее СКЗ', 'max_rms', 'rms', ' мм/с', scale),
        maximum(analysis, 'Наибольший пик', 'max_peak', 'peak', ' мм/с'),
    ]
    runs = analysis['above_threshold_runs']
    if runs:
        first_intervals = ''.join(f'<li>{e(interval(run))}</li>' for run in runs[:5])
        more = f'<p class="fine">Ещё {len(runs) - 5} интервалов показаны на графике и в таблице.</p>' if len(runs) > 5 else ''
        interpretation = f'''<div class="vib-findings"><h3>Интервалы с выраженными пиками</h3>
<ul>{first_intervals}</ul>{more}<p class="fine">Сверьте эти участки с режимом работы. Высокое отношение пика к СКЗ выделяет резкие всплески относительно уровня сигнала.</p></div>'''
    elif valid:
        interpretation = f'<p class="fine">В рассчитанных окнах пик-фактор не превысил {threshold}.</p>'
    else:
        interpretation = '<p class="fine">Пик-фактор рассчитывается для окон с ненулевым СКЗ.</p>'
    return f'<dl class="vib-summary">{"".join(metrics)}</dl>', interpretation


def channel_panel(name, channel, sample_rate, sample_count, scale):
    voltage = channel['voltage']
    raw_values = figures([('СКЗ напряжения', f'{number(voltage["rms"], 5)} В'),
                          ('Пик напряжения', f'{number(voltage["peak"], 5)} В')])
    wave = preview(name, channel['preview'], sample_rate, sample_count)
    metrics = channel['metrics']
    rows = channel.get('windows', [])
    extra = ''
    if metrics is not None and rows:
        analysis = analyze_windows(rows)
        summary, interpretation = findings(analysis, scale)
        chart = window_charts(name, rows, analysis, scale)
        window_details = window_table(rows, analysis, scale)
        whole = (f'За весь участок ({number(analysis["coverage_s"])} с): СКЗ {number(metrics["rms"], 5)} мм/с, '
                 f'пик-фактор {number(metrics["crest"], 5)}. Чувствительность {number(channel["sensitivity"])} мВ/(м/с²).')
        extra = (f'{summary}{chart}{zone_summary(rows, scale)}{interpretation}<p class="fine">{e(whole)}</p>{window_details}')
        raw = f'<details><summary>Исходное напряжение</summary><div class="vib-pane">{raw_values}{wave}</div></details>'
    else:
        raw = raw_values + wave
    return f'<section class="panel vib-pane vib-channel" aria-labelledby="vib-channel-{e(name)}"><h2 id="vib-channel-{e(name)}">Канал {e(name)}</h2>{extra}{raw}</section>'


def calibration_status(result):
    channels = result['channels']
    missing = ', '.join(name for name, channel in channels.items() if channel['sensitivity'] is None)
    if result['sample_rate_hz'] is None:
        items = ['подтверждённый период дискретизации']
        estimated = result.get('suggested_period_us')
        estimate = f' Оценка для сверки с DiSco — {number(estimated)} мкс.' if estimated is not None else ''
    else:
        items, estimate = [], ''
    if missing:
        label = 'канала' if sum(channel['sensitivity'] is None for channel in channels.values()) == 1 else 'каналов'
        items.append(f'чувствительность {label} {missing}')
    if not items:
        return ''
    text = 'Для виброскорости нужны ' if len(items) == 2 else 'Для виброскорости требуется '
    return f'''<div class="vib-findings"><h3>Параметры для виброскорости</h3>
<p>{e(text + " и ".join(items) + "." + estimate)} <a href="#vib-input">Указать параметры</a></p></div>'''


def zone_summary(rows, scale):
    if not scale:
        return ''
    counts = Counter(rms_level(row['rms'], scale) for row in rows)
    items = ''.join(f'<li><span class="vib-zone" data-rms-zone="{key}">{label}</span> {counts[key]}</li>'
                    for key, label in LEVEL_LABELS.items())
    return f'<ul class="vib-zone-info" aria-label="Количество окон по зонам СКЗ">{items}</ul>'


def scale_panel(scale, fields, error):
    fields = fields or {}
    active_profile = fields.get('scale', '')
    options = ['<option value="">Без оценки по зонам</option>']
    for key, name in SCALE_LABELS.items():
        selected = ' selected' if key == active_profile else ''
        options.append(f'<option value="{key}"{selected}>{e(name)}</option>')
    checked = ' checked' if fields.get('confirmed') == '1' else ''
    opened = ' open' if error else ''
    status = f'<p class="fine vib-scale-error" role="alert">{e(error)}</p>' if error else ''
    if scale:
        warning, critical = (number(scale[key]) for key in ('warning', 'critical'))
        ranges = (f'меньше {warning}', f'от {warning}, меньше {critical}', f'от {critical}')
        legend = ''.join(f'<li><span class="vib-zone" data-rms-zone="{key}">{label}</span> {bounds} мм/с</li>'
                         for (key, label), bounds in zip(LEVEL_LABELS.items(), ranges))
        applied = f'<ul class="vib-zone-info" aria-label="Границы зон СКЗ">{legend}</ul>'
    else:
        applied = '<p class="fine">Выберите ориентиры для встроенного шпинделя или введите пределы станка.</p>'
    title = f'Зоны СКЗ · {SCALE_LABELS[scale["profile"]]}' if scale else 'Задать зоны СКЗ'
    return f'''<div class="vib-method vib-scale">{applied}
<details{opened}><summary>{e(title)}</summary>
<form method="get" data-scale-form>
<label class="vib-field">Пороги виброскорости<select name="scale">{"".join(options)}</select></label>
<div data-custom-scale class="vib-fields">
<label class="vib-field">Повышенная, от, мм/с<input type="number" name="warning" min="0" step="any" value="{e(fields.get('warning', ''))}"></label>
<label class="vib-field">Критическая, от, мм/с<input type="number" name="critical" min="0" step="any" value="{e(fields.get('critical', ''))}"></label>
</div>
<div data-gost-scale>
<label><input type="checkbox" name="confirmed" value="1"{checked}> <span>Запись снята на корпусе встроенного шпинделя с подшипниками качения. Шпиндель работает на установившемся холостом ходу при 600–30 000 об/мин.</span></label>
<p class="fine">Ориентиры из таблицы 3 <a href="{GOST_URL}">ГОСТ Р 72040.1-2025</a>. Для сравнения используется полоса 10–5000 Гц.</p></div>
{status}<button class="button" type="submit">Применить зоны</button>
</form>
</details></div>'''


def result_panel(result, result_id, route, scale, scale_fields, scale_error):
    sample_rate = result['sample_rate_hz']
    low, high = map(number, result['band_hz'])
    period = result['sample_period_us']
    source = {'header': 'из DAT', 'manual': 'ручной ввод'}.get(result.get('sample_period_source'))
    sampling = f'{number(period)} мкс · {source}' if period is not None and source else 'Требуется сверка'
    channels = result['channels']
    has_metrics = any(channel['metrics'] is not None for channel in channels.values())
    items = [('Отсчётов на канал', number(result['sample_count'])), ('Период дискретизации', sampling)]
    if sample_rate:
        items.append(('Длительность записи', f'{number(result["sample_count"] / sample_rate)} с'))
    if has_metrics:
        method = f'Полоса {low}–{high} Гц · окно {number(result["window_s"])} с'
        edge = result.get('edge_trim_s')
        if edge:
            method += f' · по {number(edge)} с с краёв исключено'
        settings = f'<p class="fine">{e(method)}</p>'
    else:
        settings = ''
    csv_url = f'/vibration/{quote(str(result_id), safe="")}/metrics.csv{scale_query(scale)}'
    download = button(csv_url, 'Скачать CSV') if has_metrics and result_id else ''
    action = f'<div class="actions">{download}</div>' if download else ''
    panels = ''.join(channel_panel(name, channel, sample_rate, result['sample_count'], scale) for name, channel in channels.items())
    zones = scale_panel(scale, scale_fields, scale_error) if has_metrics else ''
    details = f'''<details class="vib-method"><summary>Как читать результат</summary>
<p>СКЗ показывает уровень виброскорости за окно. Пик — максимальное значение по модулю. Пик-фактор — пик, делённый на СКЗ.</p>
<p>Порог {CREST_ATTENTION_THRESHOLD} отмечает окна для просмотра. Для оценки состояния оборудования нужны режим работы, место установки датчика и критерии для этого станка.</p></details>''' if has_metrics else ''
    route_link = f'''<div class="vib-method actions">{button(f'/result/{quote(route, safe="")}/report.html#stress-test', 'Проверить сценарий в маршруте')}
<span class="fine">Стресс-тест покажет замену станка и изменения по операциям.</span></div>''' if route else ''
    return f'''<section class="panel vib-pane" id="vib-result" aria-labelledby="vib-result-title">
<div class="vib-context"><div><h1 id="vib-result-title">Анализ вибраций</h1><p class="vib-filename muted">{e(result['filename'])}</p></div>{action}</div>
{figures(items)}{settings}{calibration_status(result)}{zones}{details}{route_link}</section>{panels}'''


def render(token, result=None, result_id=None, route=None, *, scale=None, scale_fields=None, scale_error=''):
    report = result_panel(result, result_id, route, scale, scale_fields, scale_error) if result is not None else ''
    content = f'{STYLE}<div class="stack vib-page">{report}{upload(token, result, route)}</div>{SCRIPT}<script>{CHARTS}</script>'
    nav = [('/', 'Маршруты')]
    if result is not None:
        nav.extend([('#vib-result', 'Результат'), ('#vib-input', 'Загрузить запись')])
    return page('Анализ вибраций', content, nav)
