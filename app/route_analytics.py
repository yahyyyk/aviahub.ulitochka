"""Show a sequential workshop estimate and the measurements behind the forecast."""

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from math import isfinite

from forecast import MACHINES, telemetry


def _norm(value):
    number = Decimal(str(value).replace(',', '.'))
    if not number.is_finite() or number < 0:
        raise ValueError('Некорректная норма времени')
    return number


def build_schedule(result):
    """Place operations in production order using only the supplied A05 norms."""
    batch = result.get('job', {}).get('batch')
    if not isinstance(batch, int) or isinstance(batch, bool) or batch < 1:
        return None
    scheduled, excluded, stations = [], [], {}
    position = Decimal(0)
    unknown_norm = None
    stopped_at = None
    for operation in result.get('cards', []):
        status = operation['status']
        if status not in {'ready', 'review'} or not operation['machine']:
            stopped_at = stopped_at or operation['number']
            excluded.append((operation, operation['reason']))
            continue
        if stopped_at is not None:
            excluded.append((operation, f'Продолжение зависит от операции {stopped_at}.'))
            continue
        if unknown_norm is not None:
            excluded.append((operation, f'Начало зависит от длительности операции {unknown_norm}.'))
            continue
        try:
            setup = _norm(operation.get('setup_min'))
            piece = _norm(operation.get('piece_min'))
            duration = setup + batch * piece
        except (ValueError, ArithmeticError):
            unknown_norm = operation['number']
            excluded.append((operation, 'В A05_02 нет полной нормы времени для этой операции.'))
            continue
        row = dict(operation=operation, start=position, end=position + duration, duration=duration,
                   setup=setup, piece=piece, pending=status == 'review')
        scheduled.append(row)
        station = operation['machine']
        lane = stations.setdefault(station, {'minutes': Decimal(0), 'rows': []})
        lane['minutes'] += duration
        lane['rows'].append(row)
        position += duration
    return dict(batch=batch, scheduled=scheduled, excluded=excluded, stations=stations, total=position,
                pending=any(row['pending'] for row in scheduled))


SCHEDULE_CSS = '''<style>
.time-planner { display: grid; gap: 14px; }
.time-planner .panel-heading { margin: 0; }
.time-scale { display: flex; justify-content: space-between; font-size: 12px; font-variant-numeric: tabular-nums; color: var(--muted); }
.time-lanes { overflow: auto; }
.time-track { display: grid; grid-template-columns: minmax(85px, 12%) 1fr; gap: 12px; align-items: center; min-width: 420px; }
.time-track + .time-track { margin-top: 6px; }
.time-track-name { line-height: 1.2; }
.time-track-name strong { display: block; }
.time-day { position: relative; height: 33px; border: 1px solid var(--line); border-radius: var(--radius-control);
 background: repeating-linear-gradient(to right, #f3f8f5, #f3f8f5 calc(25% - 1px), #d5e4db calc(25% - 1px), #d5e4db 25%); }
.time-block { box-sizing: border-box; position: absolute; top: 3px; bottom: 3px; display: grid; place-items: center;
 background: var(--sea); border: 1px solid #fff; border-radius: 4px; overflow: hidden; color: #fff;
 font: 600 11px/1 var(--sans); font-variant-numeric: tabular-nums; text-decoration: none; }
.time-block:hover, .time-block:focus-visible { background: #094a40; }
.time-block.pending { background: #9c541c; }
.time-legend { display: flex; gap: 8px; flex-wrap: wrap; }
.time-table { min-width: 590px; }
</style>'''


def _number(value):
    return f'{value:,.2f}'.rstrip('0').rstrip('.').replace(',', '\u202f').replace('.', ',')


def _timeline(plan):
    from views import e

    total = plan['total']
    if not total:
        return ''
    marks = ''.join(f'<span>{e(_number(total * quarter / 4))}</span>' for quarter in range(5))
    lanes = []
    for station, lane in plan['stations'].items():
        share = lane['minutes'] * 100 / total
        labels = []
        for row in lane['rows']:
            if not row['duration']:
                continue
            op = row['operation']
            label = f"{op['number']} / {op['code']} · {op['name']} · {_number(row['start'])}–{_number(row['end'])} мин"
            style = f"left:{row['start'] * 100 / total:.8f}%;width:{row['duration'] * 100 / total:.8f}%"
            content = op['number'] if row['duration'] * 14 >= total else ''
            pending = ' pending' if row['pending'] else ''
            target = f"#time-{op['number']}"
            labels.append(f'<a href="{e(target)}" class="time-block{pending}" style="{e(style)}" title="{e(label)}" aria-label="{e(label)}">{e(content)}</a>')
        caption = f'{_number(lane["minutes"])} мин · {_number(share)}%'
        lanes.append(f'<div class="time-track"><div class="time-track-name"><strong class="mono">{e(station)}</strong>'
                     f'<small class="fine">{e(caption)}</small></div><div class="time-day">{"".join(labels)}</div></div>')
    return ('<div class="time-lanes"><div class="time-track" aria-hidden="true"><span class="fine">Минуты</span>'
            f'<div class="time-scale">{marks}</div></div>{"".join(lanes)}</div>')


def render_schedule(result):
    from views import e, status, table

    plan = build_schedule(result)
    if not plan or not (plan['scheduled'] or plan['excluded']):
        return ''
    batch = plan['batch']
    duration = _number(plan['total'])
    if not plan['scheduled']:
        title = 'Операции с подтверждённым временем пока не размещены'
    elif plan['excluded']:
        title = f'Оценка для доступного начала маршрута · {duration} мин'
    elif plan['pending']:
        title = f'Цикл партии после согласования · {duration} мин'
    else:
        title = f'Оценка цикла партии · {duration} мин'
    caution = ('<p class="notice">Операции на согласовании включены условно. Время их согласования не учтено.</p>'
               if plan['pending'] else '')
    rows = []
    for row in plan['scheduled']:
        op = row['operation']
        number = e(op['number'])
        ident = f'<span id="time-{number}" class="mono">{number} / {e(op["code"])}</span>'
        times = [_number(row[key]) for key in ('start', 'end', 'setup', 'piece', 'duration')]
        rows.append([ident, e(op['name']), e(op['machine']), *map(e, times)])
    schedule_table = table(['Операция', 'Наименование', 'Место', 'Начало, мин', 'Конец, мин',
                            'Тпз, мин', 'Тшт, мин', 'Партия, мин'], rows, 'time-table') if rows else ''
    full_times = f'<details><summary>Нормы и интервалы по операциям ({len(rows)})</summary>{schedule_table}</details>' if rows else ''
    blocked = [[e(f"{op['number']} / {op['code']}"), e(op['name']),
                status(op.get('status_text', 'Ожидает'), 'blocked' if op['status'] == 'blocked' else 'neutral'), e(reason)]
               for op, reason in plan['excluded']]
    missing = (f'<details open><summary>Операции без интервала ({len(blocked)})</summary>'
               f'{table(["Операция", "Наименование", "Статус", "Причина"], blocked)}</details>') if blocked else ''
    formula = (f'<p class="fine">Для партии {e(batch)} шт. длительность каждой операции равна Тпз + {e(batch)} × Тшт. '
               'Проценты на дорожках показывают долю рабочего места в показанном цикле. '
               'Очереди, смены и другие заказы в оценку не входят.</p>')
    return f'''{SCHEDULE_CSS}<section class="panel time-planner" id="batch-schedule">
<div class="panel-heading"><h2>График партии</h2><p>{e(title)}</p></div>
{formula}{caution}{_timeline(plan)}{full_times}{missing}</section>'''


TELEMETRY_FIELDS = ('spindle_temp_c', 'vibration_rms_mm_s')
MOSCOW = timezone(timedelta(hours=3))


def read_telemetry(files, moment):
    """Keep observed A08/A10_01 data in the 72 hours ending at the forecast moment."""
    if isinstance(moment, str):
        moment = datetime.fromisoformat(moment)
    start = moment - timedelta(hours=72)
    history = telemetry(files['A08'], moment)
    later = telemetry(files.get('A10_01'), moment)
    stations = {}
    for station in MACHINES:
        a08 = history.get(station, {})
        a10 = later.get(station, {})
        points = []
        for stamp, raw in sorted({**a08, **a10}.items()):
            if stamp < start:
                continue
            values = [float(raw[key]) for key in TELEMETRY_FIELDS]
            if not all(map(isfinite, values)):
                continue
            points.append({'time': stamp.astimezone(MOSCOW).isoformat(), TELEMETRY_FIELDS[0]: values[0],
                           TELEMETRY_FIELDS[1]: values[1], 'source': 'A10_01' if stamp in a10 else 'A08'})
        if points:
            stations[station] = points
    return {'start': start.astimezone(MOSCOW).isoformat(), 'moment': moment.astimezone(MOSCOW).isoformat(),
            'stations': stations}


TELEMETRY_CSS = '''<style>
.history-charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(320px, 100%), 1fr)); gap: 12px; margin-top: 12px; }
.history-chart { display: grid; gap: 5px; margin: 0; padding: 10px 12px; border: 1px solid var(--line); border-radius: var(--radius-control); }
.history-chart canvas { display: block; width: 100%; height: 190px; }
.history-key { display: flex; flex-wrap: wrap; gap: 8px 18px; margin: 12px 0 0; padding: 0; border: 0; }
.history-key label { display: flex; gap: 5px; align-items: center; cursor: pointer; }
.history-key input { accent-color: var(--sea); }
.history-key b::before { content: ''; display: inline-block; vertical-align: 3px; margin-right: 6px; width: 13px;
 height: 2px; background: var(--series-color); }
.history-data { margin-top: 12px; }
</style>'''

TELEMETRY_JS = '''<script>
(() => {
  const script = document.currentScript;
  const root = script.parentElement;
  const data = JSON.parse(script.previousElementSibling.textContent);
  const start = Date.parse(data.start), end = Date.parse(data.moment);
  const number = new Intl.NumberFormat('ru', { maximumFractionDigits: 2 });
  const clock = new Intl.DateTimeFormat('ru', { timeZone: 'Europe/Moscow', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  const stations = [...root.querySelectorAll('input[type=checkbox]')];
  for (const canvas of root.querySelectorAll('canvas')) {
    const ctx = canvas.getContext('2d');
    if (!ctx) continue;
    const field = canvas.dataset.field;
    const style = getComputedStyle(canvas);
    const draw = () => {
      const {clientWidth: width, clientHeight: height} = canvas;
      if (!width || !height) return;
      const ratio = window.devicePixelRatio || 1;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      const active = stations.filter(item => item.checked);
      let min = Infinity, max = -Infinity;
      for (const item of active) for (const point of data.stations[item.value]) {
        min = Math.min(min, point[field]);
        max = Math.max(max, point[field]);
      }
      if (!Number.isFinite(min)) { min = 0; max = 1; }
      const margin = (max - min) * .08 || .5;
      const yMin = min - margin, yMax = max + margin;
      const left = 38, right = width - 10, top = 10, bottom = height - 31;
      const x = t => left + (t - start) / (end - start) * (right - left);
      const y = v => bottom - (v - yMin) / (yMax - yMin) * (bottom - top);
      ctx.font = `12px ${style.getPropertyValue('--sans').trim() || 'system-ui'}`;
      ctx.fillStyle = style.getPropertyValue('--muted').trim();
      ctx.strokeStyle = style.getPropertyValue('--line').trim();
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      for (let i = 0; i <= 4; i++) {
        const value = yMin + (yMax - yMin) * i / 4;
        const level = y(value);
        ctx.beginPath(); ctx.moveTo(left, level); ctx.lineTo(right, level); ctx.stroke();
        ctx.fillText(number.format(value), left - 6, level, left - 7);
      }
      ctx.textBaseline = 'top';
      const marks = width < 360 ? 1 : 2;
      for (let i = 0; i <= marks; i++) {
        const time = start + (end - start) * i / marks;
        ctx.textAlign = i === 0 ? 'left' : i === marks ? 'right' : 'center';
        ctx.fillText(clock.format(time), x(time), bottom + 7);
      }
      for (const item of active) {
        const points = data.stations[item.value];
        ctx.fillStyle = ctx.strokeStyle = item.dataset.color;
        ctx.lineWidth = 1.8;
        ctx.beginPath();
        let last = null;
        for (const point of points) {
          const time = Date.parse(point.time), value = point[field];
          if (last === null || time - last > 21600000) ctx.moveTo(x(time), y(value));
          else ctx.lineTo(x(time), y(value));
          last = time;
        }
        ctx.stroke();
        for (const point of points) {
          ctx.beginPath();
          ctx.arc(x(Date.parse(point.time)), y(point[field]), 2.4, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    };
    new ResizeObserver(draw).observe(canvas);
    for (const station of stations) station.addEventListener('change', draw);
    draw();
  }
})();
</script>'''


def render_telemetry(data):
    from views import e, table

    if not data or not data.get('stations'):
        return ''
    colors = ('#006553', '#ab5830', '#355b9e')
    legend, rows = [], []
    for index, (station, points) in enumerate(data['stations'].items()):
        color = colors[index % len(colors)]
        legend.append(f'<label><input type="checkbox" value="{e(station)}" data-color="{color}" checked>'
                      f'<b style="--series-color:{color}">{e(station)}</b></label>')
        rows.extend([e(station), e(point['time'][5:16].replace('T', ' ')), e(point['source']),
                     *[e(_number(point[key])) for key in TELEMETRY_FIELDS]] for point in points)
    captions = ('Температура шпинделя, °C', 'СКЗ виброскорости, мм/с')
    figures = ''.join(f'<figure class="history-chart"><figcaption>{e(caption)}</figcaption>'
                      f'<canvas role="img" aria-label="{e(caption)}" data-field="{field}"></canvas></figure>'
                      for field, caption in zip(TELEMETRY_FIELDS, captions))
    observations = table(['Станок', 'Время, МСК', 'Источник', *captions], rows)
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('<', '\\u003c')
    return f'''{TELEMETRY_CSS}<details class="auxiliary telemetry-history">
<summary>Телеметрия за 72 часа до прогноза</summary>
<fieldset class="history-key"><legend class="fine">Станки</legend>{''.join(legend)}</fieldset>
<div class="history-charts">{figures}</div><p class="fine">Время по Москве. Точки показывают записи A08 и A10_01, разрывы видны на графике.</p>
<details class="history-data"><summary>Исходные показания</summary>{observations}</details>
<script type="application/json">{payload}</script>{TELEMETRY_JS}</details>'''
