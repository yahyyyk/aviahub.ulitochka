"""Render the local DiSco DAT upload and vibration analysis results."""

import json
from urllib.parse import quote

from views import button, e, file_field, page, table


STYLE = '''<style>
.vib-page { margin-top: 0; }
.vib-layout { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; align-items: start; }
.vib-layout:has(.vib-channel:only-child) { grid-template-columns: minmax(0, 1fr); }
.vib-pane { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; }
.vib-pane > .panel-heading { margin-bottom: 0; }
.vib-upload-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); align-items: start; gap: 16px; }
.vib-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(77px, 100%), 1fr)); gap: 9px; }
.vib-field { display: grid; align-content: start; gap: 5px; font-size: 14px; font-weight: 600; min-width: 0; }
.vib-field input { width: 100%; min-width: 0; min-height: 43px; padding: 8px 10px; border: 1px solid var(--line); border-radius: var(--radius-control); background: var(--surface); color: var(--ink); font: 500 14px/1.3 var(--sans); }
.vib-field .fine { font-weight: 400; }
.vib-section { border: 0; padding: 0; margin: 0; min-width: 0; }
.vib-section legend { font-size: 14px; font-weight: 600; padding: 0; margin-bottom: 5px; }
.vib-section > p { margin-top: 6px; }
.vib-actions { margin-top: 0; }
.vib-actions [data-error=true] { color: #842827; overflow-wrap: anywhere; }
.vib-filename { overflow-wrap: anywhere; }
.vib-summary { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(145px, 100%), 1fr)); gap: 10px 16px; margin: 0; padding: 12px; border-radius: var(--radius-control); background: var(--wash); }
.vib-summary dt { color: var(--muted); font-size: 13px; }
.vib-summary dd { margin: 0; font: 650 16px/1.25 var(--sans); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.vib-plot { min-width: 0; margin: 0; padding: 10px; border: 1px solid var(--line); border-radius: var(--radius-control); background: var(--wash); }
.vib-plot canvas { display: block; width: 100%; height: 210px; }
.vib-plot-heading { display: flex; gap: 7px 12px; align-items: baseline; flex-wrap: wrap; margin: 3px 4px 2px; }
.vib-plot-legend { display: flex; flex-wrap: wrap; gap: 4px 12px; margin: 0; padding: 0; list-style: none; }
.vib-plot-legend li { display: inline-flex; gap: 5px; align-items: center; }
.vib-plot-legend li::before { content: ''; width: 12px; border-top: 2px solid var(--series-color); }
.vib-plot-legend .vib-partial::before { width: 7px; height: 7px; border: 1.5px solid var(--muted); border-radius: 50%; }
.vib-plot figcaption { margin-top: 3px; }
.vib-channel details[open] summary { margin-bottom: 9px; }
.vib-window-table { min-width: 465px; }
@media (max-width: 920px) { .vib-upload-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 780px) { .vib-layout { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 580px) { .vib-upload-grid { grid-template-columns: minmax(0, 1fr); } }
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
      feedback.textContent = '';
    }
  });

  const tick = new Intl.NumberFormat('ru-RU', {maximumSignificantDigits: 4});
  for (const figure of document.querySelectorAll('.vib-plot')) {
    const canvas = figure.querySelector('canvas');
    const {series, rate, xLimits, windows} = JSON.parse(figure.querySelector('script').textContent);
    const ctx = canvas.getContext('2d');
    if (!ctx) continue;
    const first = series[0].points;
    const [xMin, xMax] = xLimits || [first[0][0], first[first.length - 1][0]];
    const xSpan = xMax - xMin || 1;
    let yMin = windows ? 0 : first[0][1];
    let yMax = yMin;
    for (const {points} of series) {
      for (const [, value] of points) {
        yMin = Math.min(value, yMin);
        yMax = Math.max(value, yMax);
      }
    }
    const yPadding = (yMax - yMin) * .06 || Math.abs(yMin) * .06 || .01;
    if (!windows) yMin -= yPadding;
    yMax += yPadding;
    const draw = () => {
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (!width || !height) return;
      const ratio = window.devicePixelRatio || 1;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      const left = 66, right = width - 15, top = 14, bottom = height - 31;
      const yAt = value => bottom - (value - yMin) / (yMax - yMin) * (bottom - top);
      const style = getComputedStyle(figure);
      ctx.font = `12px ${style.getPropertyValue('--sans').trim() || 'system-ui'}`;
      ctx.lineWidth = 1;
      ctx.strokeStyle = style.getPropertyValue('--line').trim();
      ctx.fillStyle = style.getPropertyValue('--muted').trim();
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      for (let i = 0; i <= 4; i++) {
        const value = yMin + (yMax - yMin) * i / 4;
        const y = yAt(value);
        ctx.beginPath();
        ctx.moveTo(left, y);
        ctx.lineTo(right, y);
        ctx.stroke();
        ctx.fillText(tick.format(value), left - 7, y);
      }
      ctx.textBaseline = 'top';
      const divisions = width < 430 ? 2 : 4;
      for (let i = 0; i <= divisions; i++) {
        const x = left + (right - left) * i / divisions;
        const position = xMin + xSpan * i / divisions;
        const value = windows ? position : rate ? position / rate : Math.round(position);
        ctx.textAlign = i === 0 ? 'left' : i === divisions ? 'right' : 'center';
        ctx.fillText(tick.format(value), x, bottom + 7);
      }
      const xAt = position => left + (position - xMin) / xSpan * (right - left);
      for (const {points, color} of series) {
        ctx.strokeStyle = color;
        ctx.lineWidth = windows ? 1.75 : 1.25;
        ctx.beginPath();
        points.forEach(([position, value], index) => {
          if (index) ctx.lineTo(xAt(position), yAt(value)); else ctx.moveTo(xAt(position), yAt(value));
        });
        ctx.stroke();
        if (windows || points.length === 1) {
          for (const [position, value, partial] of points) {
            if (points.length > 80 && !partial) continue;
            ctx.beginPath();
            ctx.arc(xAt(position), yAt(value), partial ? 4 : 2.5, 0, Math.PI * 2);
            ctx.fillStyle = partial ? style.getPropertyValue('--wash').trim() : color;
            ctx.fill();
            if (partial) ctx.stroke();
          }
        }
      }
    };
    new ResizeObserver(draw).observe(canvas);
    draw();
  }
})();
</script>'''


def number(value):
    if value is None:
        return '—'
    formatted = f'{value:,}' if isinstance(value, int) else f'{value:,.6g}'
    return formatted.replace(',', '\u202f').replace('.', ',')


def figures(items):
    cells = ''.join(f'<div><dt>{e(label)}</dt><dd>{e(value)}</dd></div>' for label, value in items)
    return f'<dl class="vib-summary">{cells}</dl>'


def upload(token, *, new_record=False):
    heading, title = ('h2', 'Новая запись') if new_record else ('h1', 'Вибрации')
    field = file_field('vib-dat', 'dat', 'Запись DiSco', '.dat', 'DAT', required=True)
    return f'''<section class="panel vib-pane" id="vib-input" aria-labelledby="vib-input-title">
<div class="panel-heading"><{heading} id="vib-input-title">{title}</{heading}></div>
<form class="vib-pane" id="vib-upload" action="/vibration" method="post" data-token="{e(token)}">
{field}
<div class="vib-upload-grid">
<label class="vib-field">Период дискретизации, мкс
<input type="number" name="period" min="0" step="any" placeholder="Из заголовка DAT">
<span class="fine">Если код дискретизации неизвестен, укажите подтверждённый период.</span></label>
<fieldset class="vib-section"><legend>Полоса и окно расчёта</legend><div class="vib-fields">
<label class="vib-field">От, Гц<input type="number" name="low" min="0" step="any" value="10" required></label>
<label class="vib-field">До, Гц<input type="number" name="high" min="0" step="any" value="5000" required></label>
<label class="vib-field">Окно, с<input type="number" name="window" min="0" step="any" value="1" required></label>
</div></fieldset>
<fieldset class="vib-section"><legend>Чувствительность, мВ/(м/с²)</legend>
<div class="vib-fields">
<label class="vib-field">Канал A<input type="number" name="sensitivity_a" min="0" step="any" placeholder="3,9"></label>
<label class="vib-field">Канал B<input type="number" name="sensitivity_b" min="0" step="any" placeholder="3,9"></label>
</div><p class="fine">Введите подтверждённую чувствительность цепи. Паспорт KD13 указывает 3,9 мВ/(м/с²).</p></fieldset>
</div>
<div class="actions vib-actions"><button class="button primary" type="submit">Разобрать запись</button><span class="fine" data-vib-feedback role="status"></span></div>
<noscript><p class="notice">Для загрузки DAT включите JavaScript.</p></noscript>
</form></section>'''


def plot(title, caption, accessible_label, series, *, rate=None, x_limits=None):
    windows = x_limits is not None
    payload = json.dumps({'series': series, 'rate': rate, 'xLimits': x_limits, 'windows': windows},
                         separators=(',', ':')).replace('<', '\\u003c')
    legend = ''
    if windows:
        items = ''.join(f'<li style="--series-color:{e(line["color"])}">{e(line["label"])}</li>' for line in series)
        if any(point[2] for point in series[0]['points']):
            items += '<li class="vib-partial">Неполное окно</li>'
        legend = f'<ul class="vib-plot-legend fine">{items}</ul>'
    return f'''<figure class="vib-plot"><div class="vib-plot-heading"><h3>{e(title)}</h3>{legend}</div>
<canvas role="img" aria-label="{e(accessible_label)}"></canvas><figcaption class="fine">{e(caption)}</figcaption>
<script type="application/json">{payload}</script></figure>'''


def preview(name, points, sample_rate):
    if not points:
        return ''
    axis = 'Время, с' if sample_rate is not None else 'Номер отсчёта'
    return plot('Напряжение, В', f'{axis} · обзор записи', f'График напряжения канала {name}',
                [{'color': '#006553', 'points': points}], rate=sample_rate)


def window_plot(name, rows):
    if not rows:
        return ''
    series = [{'label': label, 'color': color,
               'points': [[(row['start_s'] + row['end_s']) / 2, row[key], row['partial']] for row in rows]}
              for key, label, color in [('rms', 'СКЗ', '#006553'), ('peak', 'Пик', '#a74427')]]
    return plot('Виброскорость по окнам, мм/с', 'Время, с · точки в середине окон',
                f'График СКЗ и пика виброскорости по окнам, канал {name}', series,
                x_limits=[rows[0]['start_s'], rows[-1]['end_s']])


def window_table(rows):
    if not rows:
        return ''
    headers = ('Начало, с', 'Конец, с', 'СКЗ, мм/с', 'Пик, мм/с', 'Пик-фактор', 'Тип окна')
    values = [[e(number(row[key])) for key in ('start_s', 'end_s', 'rms', 'peak', 'crest')]
              + ['Неполное' if row['partial'] else 'Полное'] for row in rows]
    return f'<details><summary>Показатели по окнам ({e(number(len(rows)))})</summary>{table(headers, values, "vib-window-table")}</details>'


def channel_panel(name, channel, sample_rate):
    voltage = channel['voltage']
    values = [('СКЗ напряжения, В', number(voltage['rms'])), ('Пик напряжения, В', number(voltage['peak']))]
    wave = preview(name, channel['preview'], sample_rate)
    metrics = channel['metrics']
    sensitivity = channel['sensitivity']
    if metrics is not None:
        measures = figures([('СКЗ виброскорости, мм/с', number(metrics['rms'])),
                            ('Пик виброскорости, мм/с', number(metrics['peak'])),
                            ('Пик-фактор', number(metrics['crest']))])
        rows = channel['windows']
        detail = f'''<p class="fine">Чувствительность {e(number(sensitivity))} мВ/(м/с²)</p>
{measures}{window_plot(name, rows)}{window_table(rows)}'''
    else:
        missing = []
        if sample_rate is None:
            missing.append('подтверждённый период дискретизации')
        if sensitivity is None:
            missing.append('чувствительность канала')
        message = f'Для расчёта виброскорости укажите {" и ".join(missing)}.' if missing else (
            'Для этих параметров показатели недоступны. Проверьте полосу и длительность записи.')
        detail = f'<p class="notice">{e(message)}</p>'
    return f'<section class="panel vib-pane vib-channel"><h2>Канал {e(name)}</h2>{figures(values)}{wave}{detail}</section>'


def result_panel(result, result_id):
    sample_rate = result['sample_rate_hz']
    low, high = map(number, result['band_hz'])
    period = result['sample_period_us']
    sampling = f'{number(period)} мкс · {number(sample_rate)} Гц' if period is not None else 'Неизвестны'
    items = [('Отсчётов на канал', number(result['sample_count'])), ('Период и частота', sampling),
             ('Код дискретизации', number(result['timebase_code']))]
    source = {'header': 'Заголовок DAT', 'manual': 'Ручной ввод'}.get(result.get('sample_period_source'))
    if period is not None and source:
        items.append(('Источник периода', source))
    items.extend([('Полоса, Гц', f'{low}–{high}'), ('Окно, с', number(result['window_s']))])
    summary = figures(items)
    estimate = result.get('suggested_period_us')
    estimate_note = ''
    if period is None and estimate is not None:
        estimate_note = f'''<p class="notice">Предварительная оценка периода — {e(number(estimate))} мкс. Сверьте её с настройкой дискретизации в DiSco и <a href="#vib-input">укажите подтверждённый период</a>.</p>'''
    channels = result['channels']
    has_metrics = any(channel['metrics'] is not None for channel in channels.values())
    edge = result.get('edge_trim_s')
    edge_note = f'<p class="fine">Виброскорость рассчитана без первых и последних {e(number(edge))} с, где фильтр может влиять на пики.</p>' if edge else ''
    download = button(f'/vibration/{quote(str(result_id), safe="")}/metrics.csv', 'Скачать показатели CSV') if has_metrics and result_id else ''
    panels = ''.join(channel_panel(name, channel, sample_rate) for name, channel in channels.items())
    return f'''<section class="panel vib-pane" id="vib-result" aria-labelledby="vib-result-title">
<div class="panel-heading"><div><h1 id="vib-result-title">Вибрации</h1><p class="vib-filename">{e(result['filename'])}</p></div>{download}</div>
{summary}{estimate_note}{edge_note}</section><div class="vib-layout">{panels}</div>'''


def render(token, result=None, result_id=None):
    has_result = result is not None
    report = result_panel(result, result_id) if has_result else ''
    content = f'{STYLE}<div class="stack vib-page">{report}{upload(token, new_record=has_result)}</div>{SCRIPT}'
    nav = [('/', 'Маршруты')]
    if has_result:
        nav.extend([('#vib-result', 'Результат'), ('#vib-input', 'Новая запись')])
    return page('Вибрации', content, nav)
