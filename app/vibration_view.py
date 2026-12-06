"""Render the local DiSco DAT upload and vibration analysis results."""

import json
from pathlib import Path
from urllib.parse import quote

from vibration import CREST_ATTENTION_THRESHOLD, analyze_windows
from views import button, e, file_field, page, table


CHARTS = Path(__file__).with_name('vibration_charts.js').read_text(encoding='utf-8')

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
@media (max-width: 720px) { .vib-context, .vib-charts { grid-template-columns: minmax(0, 1fr); } .vib-context .actions { justify-self: start; } }
@media (max-width: 520px) { .vib-input-grid { grid-template-columns: minmax(0, 1fr); } .vib-plot { padding: 10px; } }
</style>'''


SCRIPT = '''<script>
(() => {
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
         bands=(), envelope=False):
    payload = json.dumps(dict(series=series, rate=rate, xLimits=x_limits, windows=windows,
                              threshold=threshold, bands=bands, unit=unit, envelope=envelope),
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


def window_charts(name, rows, analysis):
    limits = [analysis['interval_start_s'], analysis['interval_end_s']]

    def line(key, label, color):
        return dict(label=label, color=color,
                    points=[[(row['start_s'] + row['end_s']) / 2, row[key], row['partial'], index]
                            for index, row in enumerate(rows, start=1)])

    velocity = plot('Виброскорость по окнам, мм/с', f'СКЗ и пик виброскорости, канал {name}',
                    [line('rms', 'СКЗ', '#167361'), line('peak', 'Пик', '#376baa')],
                    unit='мм/с', x_limits=limits, windows=True)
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


def window_table(rows, analysis):
    headers = ('Окно', 'Начало, с', 'Конец, с', 'СКЗ, мм/с', 'Пик, мм/с', 'Пик-фактор', 'Тип окна')
    marked = {window['index'] for window in analysis['above_threshold']}
    values = []
    for index, row in enumerate(rows, start=1):
        choice = f'<button type="button" class="vib-window-choice" data-vib-window="{index}" aria-label="Выбрать окно {index} на графиках">{index}</button>'
        crest = e(number(row['crest']))
        if index in marked:
            crest = f'<strong class="vib-cell-above">{crest} <span class="vib-over">выше {analysis["crest_threshold"]}</span></strong>'
        values.append([choice, *(e(number(row[key])) for key in ('start_s', 'end_s', 'rms', 'peak')),
                       crest, 'Неполное' if row['partial'] else 'Полное'])
    return f'<details><summary>Таблица по окнам ({e(number(len(rows)))})</summary>{table(headers, values, "vib-window-table")}</details>'


def highlight(label, value, detail, *, alert=False):
    style = ' class="vib-figures-alert"' if alert else ''
    return f'<div{style}><dt>{e(label)}</dt><dd class="vib-number">{e(value)}</dd><dd class="vib-range">{e(detail)}</dd></div>'


def maximum(analysis, label, window_key, value_key, unit=''):
    window = analysis[window_key]
    if window is None:
        return highlight(label, '—', 'Нет значения')
    value = f'{number(window[value_key], 5)}{unit}'
    detail = interval(window)
    if window['partial']:
        detail += ' · неполное окно'
    return highlight(label, value, detail,
                     alert=value_key == 'crest' and window['crest'] > analysis['crest_threshold'])


def findings(analysis):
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
        maximum(analysis, 'Наибольшее СКЗ', 'max_rms', 'rms', ' мм/с'),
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


def channel_panel(name, channel, sample_rate, sample_count):
    voltage = channel['voltage']
    raw_values = figures([('СКЗ напряжения', f'{number(voltage["rms"], 5)} В'),
                          ('Пик напряжения', f'{number(voltage["peak"], 5)} В')])
    wave = preview(name, channel['preview'], sample_rate, sample_count)
    metrics = channel['metrics']
    rows = channel.get('windows', [])
    extra = ''
    if metrics is not None and rows:
        analysis = analyze_windows(rows)
        summary, interpretation = findings(analysis)
        chart = window_charts(name, rows, analysis)
        window_details = window_table(rows, analysis)
        whole = (f'За весь участок ({number(analysis["coverage_s"])} с): СКЗ {number(metrics["rms"], 5)} мм/с, '
                 f'пик-фактор {number(metrics["crest"], 5)}. Чувствительность {number(channel["sensitivity"])} мВ/(м/с²).')
        extra = (f'{summary}{chart}{interpretation}<p class="fine">{e(whole)}</p>{window_details}')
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


def result_panel(result, result_id, route):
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
    download = button(f'/vibration/{quote(str(result_id), safe="")}/metrics.csv', 'Скачать CSV') if has_metrics and result_id else ''
    action = f'<div class="actions">{download}</div>' if download else ''
    panels = ''.join(channel_panel(name, channel, sample_rate, result['sample_count']) for name, channel in channels.items())
    details = f'''<details class="vib-method"><summary>Как читать результат</summary>
<p>СКЗ показывает уровень виброскорости за окно. Пик — максимальное значение по модулю. Пик-фактор — пик, делённый на СКЗ.</p>
<p>Порог {CREST_ATTENTION_THRESHOLD} отмечает окна для просмотра. Для оценки состояния оборудования нужны режим работы, место установки датчика и критерии для этого станка.</p></details>''' if has_metrics else ''
    route_link = f'''<div class="vib-method actions">{button(f'/result/{quote(route, safe="")}/report.html#stress-test', 'Проверить сценарий в маршруте')}
<span class="fine">Стресс-тест покажет замену станка и изменения по операциям.</span></div>''' if route else ''
    return f'''<section class="panel vib-pane" id="vib-result" aria-labelledby="vib-result-title">
<div class="vib-context"><div><h1 id="vib-result-title">Анализ вибраций</h1><p class="vib-filename muted">{e(result['filename'])}</p></div>{action}</div>
{figures(items)}{settings}{calibration_status(result)}{details}{route_link}</section>{panels}'''


def render(token, result=None, result_id=None, route=None):
    report = result_panel(result, result_id, route) if result is not None else ''
    content = f'{STYLE}<div class="stack vib-page">{report}{upload(token, result, route)}</div>{SCRIPT}<script>{CHARTS}</script>'
    nav = [('/', 'Маршруты')]
    if result is not None:
        nav.extend([('#vib-result', 'Результат'), ('#vib-input', 'Загрузить запись')])
    return page('Анализ вибраций', content, nav)
