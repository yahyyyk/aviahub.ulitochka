"""Local dashboard and guided presentation of the calculated workshop route."""

from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote

from digital_thread import operation_anchor
from part_diagram import render as render_part_diagram
from report_data import control_for_display, explain_risk_reason

CSS = Path(__file__).with_name('interface.css').read_text(encoding='utf-8')
MOSCOW = timezone(timedelta(hours=3))
AGENT_INPUTS = {
    'norms.json': 'Правила цеха A04 и формы A07',
    'inputs-and-geometry.json': 'Модель STEP и требования A02',
    'forecast.json': 'Показания станков и журнал событий A08/A09',
    'route.json': 'Геометрия, правила, прогноз и доступность',
    'transitions.json': 'Операции, требования, оснастка и режимы A05/A06',
    'documentation.json': 'Маршрут, переходы, контроль и формы A07',
}


def e(value):
    return escape(str(value if value is not None else '—'), quote=True)


def table(headers, rows, css='', *, row_states=None, row_ids=None):
    head = ''.join(f'<th scope="col">{e(x)}</th>' for x in headers)
    body = []
    for index, row in enumerate(rows):
        state = f' data-route-state="{e(row_states[index])}"' if row_states is not None else ''
        anchor = f' id="{e(row_ids[index])}" class="report-row" tabindex="-1"' if row_ids is not None else ''
        cells = ''.join(f'<td>{cell}</td>' for cell in row)
        body.append(f'<tr{anchor}{state}>{cells}</tr>')
    return f'<div class="table-wrap" tabindex="0"><table class="{css}"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def button(href, label, style=''):
    return f'<a class="button {style}" href="{e(href)}">{e(label)}</a>'


def status(value, style=''):
    return f'<span class="tag {style}">{e(value)}</span>'


def page(title, content, nav=(), home='/'):
    menu = ''.join(f'<a href="{e(link)}">{e(label)}</a>' for link, label in nav)
    script = '''<script>
    document.addEventListener('submit', event => {
      const submit = event.submitter;
      if (!submit) return;
      if (submit.getAttribute('aria-busy') === 'true') { event.preventDefault(); return; }
      submit.setAttribute('aria-busy', 'true');
      const state = event.target.closest('section')?.querySelector('.runstate');
      if (state) state.textContent = submit.dataset.busyCopy || 'Идёт расчёт и оформление карт…';
    });
    const reportViews = [...document.querySelectorAll('[data-report-view]')];
    function anchorId(hash) {
      const id = hash.slice(1);
      try { return decodeURIComponent(id); }
      catch { return id; }
    }
    function revealSection(scroll = false) {
      const target = document.getElementById(anchorId(location.hash));
      const activeView = target?.closest('[data-report-view]') || reportViews[0];
      reportViews.forEach(view => { view.hidden = view !== activeView; });
      document.querySelectorAll('[data-report-link]').forEach(link => {
        if (link.dataset.reportLink === activeView?.dataset.reportView) link.setAttribute('aria-current', 'location');
        else link.removeAttribute('aria-current');
      });
      for (let parent = target; parent; parent = parent.parentElement) {
        if (parent.tagName === 'DETAILS') parent.open = true;
      }
      if (target?.classList.contains('report-row')) {
        if (target.hidden && routeFilter) {
          const option = [...routeFilter.querySelectorAll('input[type="radio"]')]
            .find(input => input.value === target.dataset.routeState) || routeFilter.querySelector('input[value="all"]');
          option.checked = true;
          filterRoute();
        }
        requestAnimationFrame(() => {
          target.focus({preventScroll: true});
          target.scrollIntoView({block: 'nearest', inline: 'nearest'});
        });
      } else if (scroll && target) {
        requestAnimationFrame(() => {
          if (target.id === activeView?.dataset.reportView) window.scrollTo(0, 0);
          else target.scrollIntoView({block: 'start'});
        });
      }
    }
    function updateFileField(input) {
      const field = input.closest('[data-file-field]');
      const name = field?.querySelector('[data-file-name]');
      if (!name) return;
      const file = input.files[0];
      field.classList.add('picker-ready');
      name.hidden = false;
      name.textContent = file?.name || 'Файл не выбран';
    }
    const equipment = document.getElementById('equipment-select');
    function updateEquipment() {
      if (!equipment) return;
      const count = equipment.querySelectorAll('input[name=unavailable]:checked').length;
      const output = equipment.querySelector('.equipment-summary');
      output.hidden = count === 0;
      output.textContent = `Исключено: ${count}`;
    }
    const routeFilter = document.querySelector('[data-route-filter]');
    function filterRoute() {
      if (!routeFilter) return;
      const state = routeFilter.querySelector('input:checked')?.value || 'all';
      const rows = [...document.querySelectorAll('#route [data-route-state]')];
      for (const row of rows) row.hidden = state !== 'all' && row.dataset.routeState !== state;
      routeFilter.querySelector('output').textContent = `Показано: ${rows.filter(row => !row.hidden).length} из ${rows.length}`;
    }
    const fileFields = document.querySelectorAll('[data-file-field] input[type=file]');
    for (const input of fileFields) input.addEventListener('change', () => updateFileField(input));
    const savedSearch = document.getElementById('saved-search');
    const savedRows = [...document.querySelectorAll('[data-part-search]')];
    function searchKey(value) {
      return value.normalize('NFKC').toLocaleLowerCase('ru').replace(/[‐‑‒–—−]/g, '-').trim();
    }
    function filterSaved() {
      if (!savedSearch) return;
      const terms = searchKey(savedSearch.value).split(/\\s+/).filter(Boolean);
      let found = 0;
      for (const row of savedRows) {
        row.hidden = !terms.every(term => searchKey(row.dataset.partSearch).includes(term));
        if (!row.hidden) found++;
      }
      const feedback = document.getElementById('saved-search-result');
      feedback.hidden = !terms.length;
      feedback.textContent = found ? `Найдено: ${found}` : 'Детали не найдены';
    }
    if (savedSearch) {
      savedSearch.closest('.saved-search').hidden = false;
      savedSearch.addEventListener('input', filterSaved);
    }
    equipment?.addEventListener('change', updateEquipment);
    if (routeFilter) {
      routeFilter.hidden = false;
      routeFilter.addEventListener('change', filterRoute);
    }
    function restoreControls() {
      fileFields.forEach(updateFileField);
      updateEquipment();
      filterRoute();
      filterSaved();
    }
    restoreControls();
    revealSection(Boolean(location.hash));
    window.addEventListener('hashchange', () => revealSection(true));
    document.addEventListener('click', event => {
      const link = event.target.closest('a[href^="#"]');
      if (link && anchorId(link.hash) === anchorId(location.hash)) {
        requestAnimationFrame(() => revealSection(true));
      }
    });
    window.addEventListener('pageshow', event => {
      if (event.persisted) {
        restoreControls();
        revealSection();
        document.querySelectorAll('[aria-busy="true"]').forEach(button => button.removeAttribute('aria-busy'));
        document.querySelectorAll('.runstate').forEach(state => state.textContent = '');
      }
    });
    </script>'''
    return f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(title)}</title><link rel="icon" href="data:,"><style>{CSS}</style></head>
<body><a class="skip" href="#content">К содержанию</a>
<header class="topbar"><div class="shell topbar-inner"><a class="brand" href="{e(home)}"><span class="brand-icon" aria-hidden="true">⌖</span>Маршрут под замену</a><nav class="nav" aria-label="Разделы">{menu}</nav></div></header>
<main class="shell" id="content">{content}</main>{script}</body></html>'''


def availability_controls(token, run_id, machines):
    if not machines:
        return ''
    options = []
    for key, item in machines.items():
        available = item['available']
        name = {'control': 'Технический контроль', 'transport': 'Перемещение'}.get(item['category'], item['model'])
        options.append(f'''<label class="machine-toggle"><input type="checkbox" name="unavailable" value="{e(key)}" aria-label="Исключить {e(key)} · {e(name)}"{'' if available else ' checked'}>
<span class="machine-toggle-body"><strong class="mono">{e(key)}</strong><span>{e(name)}</span></span></label>''')
    form_keys = f'<input type="hidden" name="token" value="{e(token)}"><input type="hidden" name="previous" value="{e(run_id)}">'
    return f'''<details class="equipment-details" id="availability">
<summary>Доступность оборудования</summary>
<p class="fine">Отметьте недоступные рабочие места.</p>
<form method="post" action="/availability" id="equipment-select">{form_keys}
<div class="machine-toggles">{''.join(options)}</div>
<div class="upload-footer"><button class="button primary" type="submit" data-busy-copy="Пересчитываем маршрут…">Пересчитать маршрут</button>
<output class="equipment-summary fine" aria-live="polite" hidden></output></div></form></details>'''


ROUTE_STATES = {
    'ready': ('Маршрут рассчитан', ''),
    'review': ('Требуется решение', 'alert'),
    'blocked': ('Маршрут остановлен', 'blocked'),
}


def version_link(run_id):
    return f'/result/{quote(run_id, safe="")}/report.html'


def time_tag(stamp):
    if not stamp:
        return ''
    try:
        moment = datetime.fromisoformat(stamp).astimezone(MOSCOW)
    except (ValueError, TypeError):
        return ''
    return f'<time datetime="{e(stamp)}" title="Московское время">{moment:%d.%m.%Y %H:%M}</time>'


def workspace_action(token, endpoint, identity, label, name):
    return f'''<form method="post" action="/{endpoint}" class="workspace-action">
<input type="hidden" name="token" value="{e(token)}"><input type="hidden" name="workspace_id" value="{e(identity)}">
<button type="submit" class="workspace-button" aria-label="{e(label)} · {e(name)}">{label}</button></form>'''


def workspace_card(workspace, token):
    current = workspace['current']
    revisions = workspace['previous_versions']
    meta = current['metadata']
    limits = ' × '.join(f'{value:g}' for value in meta.get('dimensions', []))
    label, style = ROUTE_STATES[current['route_state']]
    operation_count = current['operation_count']
    suffix = operation_count % 100
    unit = 'операций' if 11 <= suffix <= 14 else {1: 'операция', 2: 'операции', 3: 'операции', 4: 'операции'}.get(operation_count % 10, 'операций')
    facts = [f'{operation_count} {unit}']
    if limits:
        facts.insert(0, f'{limits} мм')
    updated = meta.get('_saved_at')
    timestamps = [version['metadata'].get('_saved_at') for version in [current, *revisions]]
    created = min((value for value in timestamps if value), default=None)
    first, last = time_tag(created), time_tag(updated)
    dates = f'<p class="workspace-dates fine">Добавлена {first}' if first else ''
    if dates:
        if last and updated != created:
            dates += f' <span aria-hidden="true">·</span> Обновлена {last}'
        dates += '</p>'
    versions = ''
    if revisions:
        items = []
        for version in [current, *revisions]:
            previous_id = version['previous_run_id']
            name = 'Пересчёт' if previous_id else 'Исходный расчёт'
            state, tone = ROUTE_STATES[version['route_state']]
            marker = ' · текущая версия' if version is current else ''
            href = version_link(version['run_id'])
            stamp = time_tag(version['metadata'].get('_saved_at'))
            items.append(f'<li><a href="{e(href)}">{e(name + marker)}</a><span class="fine">{stamp}</span>{status(state, tone)}</li>')
        versions = f'<details class="version-history"><summary>Версии маршрута ({len(revisions)+1})</summary><ul>{"".join(items)}</ul></details>'
    title = e(workspace['part_name'])
    href = e(version_link(current['run_id']))
    state = status(label, style) if style else f'<span class="assigned-state fine">{e(label)}</span>'
    remove = workspace_action(token, 'archive', workspace['workspace_id'], 'Удалить', workspace['part_name'])
    return f'''<article class="workspace-card" data-part-search="{e(workspace['part_id'])} {title}"><div class="workspace-head">
<h3><a class="workspace-link" href="{href}">{title}</a></h3><p class="workspace-facts fine">{e(' · '.join(facts))}</p>{dates}</div>
<div class="workspace-actions">{state}{remove}</div>{versions}</article>'''


def archive_panel(archive, token):
    if not archive:
        return ''
    rows = []
    for entry in archive:
        restore = workspace_action(token, 'restore', entry['workspace_id'], 'Восстановить', entry['part_name'])
        expires = time_tag(entry['expires_at'])
        rows.append(f'''<article class="workspace-card"><div class="workspace-head">
<h3>{e(entry['part_name'])}</h3><p class="workspace-dates fine">Восстановление до {expires}</p></div>
<div class="workspace-actions">{restore}</div></article>''')
    return f'''<details class="saved-archive" id="archive"><summary>Архив ({len(archive)})</summary>
<div class="workspace-grid">{''.join(rows)}</div></details>'''


def file_field(key, name, label, extensions, format_label, *, required=False):
    return f'''<label class="file-field" data-file-field>
<span class="file-field-copy"><span class="file-field-label" id="{e(key)}-label">{e(label)}</span>
<span class="file-field-format" id="{e(key)}-format">{e(format_label)}</span></span>
<span class="file-field-picker"><input type="file" id="{e(key)}" name="{e(name)}" accept="{e(extensions)}" aria-labelledby="{e(key)}-label" aria-describedby="{e(key)}-format"{' required' if required else ''}>
<span class="file-field-action" aria-hidden="true">Выбрать файл</span>
<span class="file-field-name" data-file-name role="status" hidden></span></span></label>'''


def upload_panel(token, previous, *, llm_available=False):
    opts = ''.join(f'<option value="{e(run)}">{e(label)} · {e(run[-8:])}</option>' for run, label in previous)
    assignment_extensions = '.docx,.xlsx,.txt' if llm_available else '.docx,.xlsx'
    assignment_hint = 'DOCX / XLSX · TXT с LLM' if llm_available else 'DOCX / XLSX'
    fields = [
        ('step', 'Модель детали', '.step,.stp', 'STEP / STP', True),
        ('a02', 'Требования к детали (A02)', '.csv,.xlsx', 'CSV / XLSX', True),
        ('a03', 'Производственное задание (A03)', assignment_extensions, assignment_hint, True),
        ('readings', 'Показания для прогноза (A10_01)', '.csv', 'CSV', False),
        ('availability', 'Доступность станков (A10_03)', '.csv', 'CSV', False),
    ]
    uploads = [file_field(f'upload-{key}', key, label, ext, hint, required=required)
               for key, label, ext, hint, required in fields]
    llm_option = '''<div class="upload-option">
<label><input type="checkbox" name="llm" value="1"> Использовать LLM для разбора входов и проверки расчёта</label>
<p class="fine">Провайдер получит фрагменты A02/A03 и сводку расчёта.</p>
</div>''' if llm_available else ''
    comparison = f'''<label class="form-field">Сравнить с сохранённой версией
<select name="previous"><option value="">Без сравнения</option>{opts}</select></label>''' if opts else ''
    return f'''<section class="panel upload-panel" id="upload" aria-labelledby="upload-title"><div class="panel-heading"><h1 id="upload-title">Новый маршрут</h1></div>
<form method="post" enctype="multipart/form-data" action="/upload">
<input type="hidden" name="token" value="{e(token)}"><div class="upload-fields">{''.join(uploads[:3])}</div>
<details class="upload-settings"><summary>Дополнительные настройки</summary><div class="upload-options">
<div class="upload-fields">{''.join(uploads[3:])}</div>{comparison}
<div class="upload-option">
<label><input type="checkbox" name="training_shop" value="1"> Подключить дополнительный каталог для глухих отверстий</label>
<p class="fine">Каталог содержит учебные приспособления и режимы.</p>
</div>{llm_option}</div></details>
<div class="upload-footer"><button class="button primary" type="submit">Рассчитать маршрут</button><span class="runstate" role="status"></span></div></form></section>'''


def launcher(token, previous, error='', runs=None, *, llm_available=False, archive=()):
    from workbench import group_runs

    saved = runs or {}
    groups = group_runs(saved)
    cards = ''.join(workspace_card(workspace, token) for workspace in groups)
    rows = f'''<div class="saved-search" hidden><label for="saved-search">Поиск по деталям</label>
<input type="search" id="saved-search" autocomplete="off" placeholder="Название или код детали">
<output id="saved-search-result" class="fine" aria-live="polite" hidden></output></div>
<div class="workspace-grid">{cards}</div>''' if cards else '<p class="fine saved-empty">Сохранённых деталей пока нет.</p>'
    workbench = f'''<details class="panel saved-runs" id="parts">
<summary class="saved-runs-summary">Сохранённые детали <span class="fine">({len(groups)})</span></summary>
{rows}{archive_panel(archive, token)}</details>'''
    error_html = f'<p class="notice" role="alert">{e(error)}</p>' if error else ''
    upload = upload_panel(token, previous, llm_available=llm_available)
    content = f'<div class="stack intake-page">{error_html}{upload}{workbench}</div>'
    return page('Расчёт маршрута', content, [('/vibration', 'Вибрации')])


def condition_controls(token, run_id):
    field = file_field('condition-file', 'availability', 'Доступность оборудования', '.csv', 'CSV', required=True)
    return f'''<details class="equipment-details" id="condition"><summary>Импорт доступности A10_03</summary>
<form method="post" action="/condition" enctype="multipart/form-data" class="condition-form">
<input type="hidden" name="token" value="{e(token)}"><input type="hidden" name="previous" value="{e(run_id)}">
{field}
<div><button class="button primary" type="submit">Применить и пересчитать</button></div></form></details>'''


def recalculate_panel(token, run_id, machines):
    return f'''<section class="panel recalculate-panel" id="recalculate" aria-label="Изменить доступность">
{availability_controls(token, run_id, machines)}{condition_controls(token, run_id)}
<p class="runstate" role="status"></p></section>'''


def section(ident, title, body, note=''):
    hint = f'<p>{e(note)}</p>' if note else ''
    return f'<section class="panel" id="{ident}"><div class="panel-heading"><h2>{e(title)}</h2>{hint}</div>{body}</section>'


def reuse_panel(preparation):
    if not preparation:
        return ''
    elapsed = preparation.get('elapsed_seconds')
    baseline = preparation.get('baseline_elapsed_seconds')
    timing = ''
    if isinstance(elapsed, (int, float)):
        measured = f'{elapsed * 1000:.0f} мс'
        if isinstance(baseline, (int, float)):
            measured = f'{baseline * 1000:.0f} → {measured}'
        timing = f'<p class="fine">Время подготовки <strong>{measured}</strong></p>'
    if preparation.get('status') == 'reused':
        summary = 'Повторно использованы нормативы, геометрия и прогноз. Назначения, переходы и карты пересчитаны.'
    else:
        summary = 'Входы рассчитаны заново.'
    reason = preparation.get('reason')
    detail = f'<p class="fine">{e(reason)}</p>' if reason else ''
    return f'''<details class="comparison-method"><summary>Подготовка входов</summary>
<div class="reuse"><p>{summary}</p>{detail}{timing}</div></details>'''


def compare_panel(result, packaged=False):
    diff = result.get('diff')
    if diff is None:
        return ''
    anchors = {f'{op["number"]} / {op["code"]}': operation_anchor(op) for op in result['cards']}
    rows = []
    for row in diff['changes']:
        code, _, name = row['operation'].partition(' · ')
        anchor = anchors.get(code)
        label = f'<a class="mono" href="#{e(anchor)}">{e(code)}</a><br>{e(name)}' if anchor else e(row['operation'])
        rows.append([label, e(row['before']), e(row['after']), e(explain_risk_reason(row['why']))])
    full = table(['Операция', 'Было', 'Стало', 'Почему'], rows, 'diff-table') if rows else '<p>Назначения и статусы совпали.</p>'
    availability = ' · '.join(diff['availability'])
    before_id = result.get('previous_run_id')
    previous_link = f'<a href="../{quote(before_id, safe="")}/report.html">Исходная версия</a>' if before_id and not packaged else ''
    reuse = reuse_panel(result.get('preparation'))
    links = f'<div class="compare-links">{previous_link}{reuse}</div>' if previous_link or reuse else ''
    return section('diff', 'Было → стало → почему', f'{full}{links}', availability)


def risk_panel(forecast, readings):
    details = table(['Станок', 'Оценка риска', 'Наблюдения', 'Влияние на маршрут'],
                    [[e(row['machine']), e(row['risk_text']), e(row['evidence']), e(row['influence'])]
                     for row in forecast['rows']])
    notes = ''.join(f'<li>{e(note)}</li>' for note in forecast['notes'])
    metrics = table(['Показатель', 'Модель', 'Базовый прогноз'], [[e(item) for item in row] for row in forecast['metrics']])
    hint = ''
    if not readings and forecast['rows'] and all(row['risk_text'] == 'Нет прогноза' for row in forecast['rows']):
        hint = '<p class="section-copy">Для прогноза нужны актуальные показания. При загрузке детали добавьте CSV A10_01 в «Дополнительных настройках».</p>'
    elif readings and readings.get('file'):
        hint = f'<p class="section-copy fine">Показания · {e(readings["file"])}</p>'
    body = f'''{hint}{details}<details class="calculation-option">
<summary>Метрики проверки прогноза</summary>{metrics}<ul class="notes">{notes}</ul></details>'''
    moment = forecast['moment']
    try:
        timestamp = datetime.fromisoformat(moment)
        timezone = f'UTC{timestamp.strftime("%z")[:3]}:{timestamp.strftime("%z")[3:]}' if timestamp.tzinfo else ''
        moment = f'{timestamp:%d.%m.%Y %H:%M} {timezone}'.strip()
    except ValueError:
        pass
    return section('risk', 'Прогноз отказа станков на 24 часа', body, moment)


def roles_panel(result):
    phases = [('Готовит вход', result['agents'][:3]), ('Принимает решение', result['agents'][3:5]), ('Оформляет', result['agents'][5:])]
    prepared = result.get('preparation', {}).get('roles', {})
    names = {'norms.json': 'norms', 'inputs-and-geometry.json': 'geometry', 'forecast.json': 'forecast'}
    cards = []
    for phase, roles in phases:
        for role in roles:
            file = role['file']
            cached = status('Повторно использован') if prepared.get(names.get(file), {}).get('status') == 'reused' else ''
            cards.append(f'''<article class="agent"><p class="eyebrow">{e(phase)}</p><h3>{e(role['label'])}</h3>
<p>{e(AGENT_INPUTS.get(file, ''))}</p><p><strong>{e(role['summary'])}</strong></p><p>Дальше · {e(role['consumer'])}</p>{cached}
<a href="{e(file)}">Открыть результат роли</a></article>''')
    source_list = ''.join(f'<li><code>{e(code)}</code> {e(info["file"])}</li>' for code, info in result['sources'].items())
    return section('roles', 'Как связаны шесть ролей', f'<div class="agents">{"".join(cards)}</div><details class="upload-footer"><summary>Входные файлы</summary><ul class="notes source-list">{source_list}</ul></details>')


def route_panel(cards):
    levels = {'review': 'alert', 'blocked': 'blocked', 'waiting': 'neutral'}
    control = control_for_display(cards)
    operations = [control if op['code'] == 'OP80' else op for op in cards]
    states = ['waiting' if op['status'] == 'ready' and op.get('control_status_text') == 'Ожидает решения технолога'
              else op['status'] for op in operations]
    rows = []
    reasons = {}
    for op, state in zip(operations, states):
        context = explain_risk_reason(op['reason'])
        label = f'{op["number"]} / {op["code"]}'
        if context and state in {'ready', 'waiting'}:
            reasons.setdefault(context, []).append(label)
            context = ''
        equipment = f'<strong class="mono">{e(op["machine"])}</strong><span class="cell-subtitle">{e(op["workplace"])}</span>' if op['machine'] else '—'
        display_status = op.get('control_status_text') or op['status_text']
        assignment = (f'<span class="assigned-state">{e(display_status)}</span>' if state == 'ready'
                      else status(display_status, levels.get(state, '')))
        rows.append([
            f'<strong>{e(op["name"])}</strong><span class="cell-subtitle mono">{e(label)}</span>',
            equipment,
            assignment + (f'<span class="cell-subtitle">{e(context)}</span>' if context else ''),
        ])
    filters = ''
    if len(set(states)) > 1:
        labels = {'all': 'Все', 'ready': 'Готовы', 'review': 'На согласование', 'blocked': 'Остановлены', 'waiting': 'Ожидают'}
        options = ''.join(f'<label><input type="radio" name="route-view" value="{key}"{" checked" if key == "all" else ""}>'
                          f'<span>{label}</span></label>' for key, label in labels.items() if key == 'all' or key in states)
        filters = f'''<div class="route-controls" data-route-filter hidden>
<fieldset class="route-segments" aria-label="Показывать операции по статусу">{options}</fieldset>
<output class="route-filter-summary fine" aria-live="polite"></output></div>'''
    anchors = [operation_anchor(op) for op in operations]
    route = table(['Операция', 'Рабочее место', 'Статус'], rows, 'route-table',
                  row_states=states, row_ids=anchors)
    proof = ''
    if reasons:
        items = [[e(', '.join(labels)), e(reason)] for reason, labels in reasons.items()]
        proof = f'<details class="calculation-option"><summary>Основания назначений</summary>{table(["Операции", "Основание"], items)}</details>'
    return section('route', 'Операции маршрута', filters + route + proof)


def control_panel(op):
    controls = op['controls']
    tone = '' if op['control_status_text'] == 'План контроля рассчитан' else 'alert'
    tags = status(op['control_status_text'], tone)
    machine = e(op['machine'] or 'рабочее место не назначено')
    header = f'<div class="control-summary">{tags}<span class="fine">{machine}</span></div>'
    reason = f'<p class="section-copy">{e(op["reason"])}</p>' if tone else ''
    rows = [[e(row['id']), e(f"{row['element']} · {row['parameter']}"), e(row['criterion']), e(row['method'])]
            for row in controls]
    anchors = [f'inspection-{index}' for index in range(len(rows))]
    preview = table(['A02', 'Что проверить', 'Критерий годности', 'Метод и прибор'], rows,
                    'inspection-table', row_ids=anchors) if rows else ''
    return section('control', 'Технический контроль', f'{header}{reason}{preview}', f'{op["number"]} / OP80')


def handoff_panel(result, online):
    documents = [('cards.pdf', 'Технологические карты')]
    if result.get('control_file') or (online and any(op['controls'] for op in result['cards'])):
        documents.append(('control.pdf', 'Карта технического контроля'))
    documents.append(('forecast.pdf', 'Прогноз отказов'))
    if result.get('sketch_file'):
        documents.append((result['sketch_file'], 'Карта эскизов'))
    if result.get('editable_cards'):
        documents.append((result['editable_cards'], 'Редактируемые карты'))
    if result.get('questions'):
        documents.append(('questions.txt', 'Уточнения технологу'))
    rows = ''.join(f'''<li class="document-row"><a class="document-link" href="{e(path)}">{e(title)}</a>
<small class="document-format">{e(Path(path).suffix.lstrip('.').upper())}</small></li>'''
                   for path, title in documents)
    whole = button('package.zip', 'Скачать комплект ZIP', 'primary') if online else ''
    return f'''<section class="panel handoff-panel" id="files"><div class="handoff-head">
<h2>Комплект документов</h2>{whole}</div><ul class="document-index">{rows}</ul></section>'''


def questions_panel(result):
    questions = result.get('questions') or ()
    if not questions:
        return ''
    pending = result.get('stop') or any(op['status'] == 'review' for op in result['cards'])
    label = 'Вопросы технологу' if pending else 'Подтвердить перед изготовлением'
    intro = '' if pending else '<p class="fine">Рабочие места назначены по исходным данным. Условия изготовления подтверждает технолог.</p>'
    items = ''.join(f'<li>{e(explain_risk_reason(question))}</li>' for question in questions)
    return f'''<details class="report-questions" id="questions"><summary>{label}
<span class="question-count">({len(questions)})</span></summary>{intro}<ul class="notes">{items}</ul></details>'''


def llm_audit_panel(audit):
    states = {
        'verified': 'Проверка пройдена',
        'mock': 'Проверка пройдена на подставном API.',
        'unavailable': 'Локальная проверка пройдена. Ответ внешней модели не получен или непригоден.',
        'review': 'Локальная проверка пройдена. Есть замечания для технолога.',
    }
    summary = states.get(audit['status'], 'Проверьте журнал.')
    notices = ''.join(f'<li>{e(notice)}</li>' for notice in audit['notices'])
    notices = f'<ul>{notices}</ul>' if notices else ''
    return section(
        'llm-audit',
        'Проверка прогона',
        f'<p class="section-copy">{e(summary)}</p>'
        f'<p class="fine">{e(audit["provider"])} · {e(audit["model"])} · '
        f'попыток исправления: {e(audit["repairs"])} · перезапусков: {e(audit["restarts"])}</p>'
        f'{notices}<div class="links"><a href="llm-audit.json">Открыть журнал проверки</a></div>',
    )


def auxiliary(label, body):
    return f'<details class="auxiliary"><summary>{e(label)}</summary>{body}</details>' if body else ''


def result_page(result, *, online=False, packaged=False, offline_home='#content', recalculate='',
                stress_form='', stress_simulation=None, stress_error='', run_id=None):
    from digital_thread import render as render_thread
    from machine_decision import render as render_machine_decision
    from part_3d import render as render_3d
    from route_analytics import render_schedule, render_telemetry
    from stress_view import render as render_stress

    job = result['job']
    cards = result['cards']
    diff = result.get('diff')
    if result['stop']:
        badge = status('Маршрут остановлен', 'blocked')
    elif any(op['status'] == 'review' for op in cards):
        badge = status('Требуется решение технолога', 'alert')
    else:
        badge = status('Пересчитан' if diff is not None else 'Рассчитан')
    dimensions = ' × '.join(f'{v:g}' for v in result['dimensions'])
    size = f'<div><dt>Габариты STEP</dt><dd>{e(dimensions)} мм</dd></div>' if dimensions else ''
    features = (result.get('diagram_data') or result.get('sketch_data') or {}).get('elements')
    body_3d = render_3d(result.get('part_3d'), features, shared_picker=True)
    picture = render_part_diagram(result, shared_picker=True)
    thread = render_thread(result, model=body_3d, projection=picture)
    if not thread and (body_3d or picture):
        model = f'<div id="model-3d">{render_3d(result["part_3d"], features)}</div>' if body_3d else ''
        projection = render_part_diagram(result)
        thread = section('chain', 'Геометрия детали', model + projection)
    stress = render_stress(result.get('stress_test'), form=stress_form, simulation=stress_simulation,
                           error=stress_error, has_json=bool(result.get('stress_test_file')))
    control = control_for_display(cards)
    saved = time_tag(result.get('_saved_at'))
    saved_line = f'<p class="report-saved fine">Версия от {saved}</p>' if saved else ''
    stop = f'<p class="notice critical" role="alert">{e(result["stop"])}</p>' if result['stop'] else ''
    summary = f'''<header class="report-header"><div>
<h1>{e(job['name'])}</h1>
<dl class="report-meta"><div><dt>Материал</dt><dd>{e(job['material'])}</dd></div>
{size}<div><dt>Партия</dt><dd>{e(job['batch'])} шт.</dd></div></dl>{saved_line}
</div>{badge}</header>{stop}'''
    audit = result.get('llm')
    inspection = control_panel(control) if control else ''
    selection = render_machine_decision(result)
    diagnostics = section('details', 'Сведения о расчёте', ''.join([
        auxiliary('Проверка станка для операции', f'<div id="machine-decision">{selection}</div>' if selection else ''),
        auxiliary('Прогноз отказов', risk_panel(result['forecast_view'], result.get('sources', {}).get('A10_01'))),
        auxiliary('Стресс-тест', stress),
        auxiliary('График партии', render_schedule(result)),
        render_telemetry(result.get('recent_telemetry')),
        auxiliary('Роли и входные файлы', roles_panel(result)),
        auxiliary('Проверка прогона', llm_audit_panel(audit) if audit else ''),
    ]))
    route = (f'{compare_panel(result, packaged)}{questions_panel(result)}'
             f'{recalculate}{route_panel(cards)}')
    sections = [('work-route', 'Маршрут', f'<div id="work-route">{route}</div>'), ('chain', 'Деталь', thread),
                ('control', 'Техконтроль', inspection), ('files', 'Документы', handoff_panel(result, online and not packaged)),
                ('details', 'Расчёт', diagnostics)]
    links = ''.join(f'<a href="#{anchor}" data-report-link="{anchor}">{label}</a>' for anchor, label, body in sections if body)
    screens = ''.join(f'<div data-report-view="{anchor}">{body}</div>' for anchor, _, body in sections if body)
    content = f'''{summary}<nav class="report-sections" aria-label="Разделы отчёта">{links}</nav>{screens}'''
    home = '/' if online else offline_home
    nav = [('/#parts', 'Сохранённые детали')] if online else []
    if online and run_id and result.get('stress_test'):
        nav.append((f'/vibration?route={quote(run_id, safe="")}', 'Вибрации'))
    return page(f'{job["part_id"]} · Маршрут под замену', content, nav, home=home)
