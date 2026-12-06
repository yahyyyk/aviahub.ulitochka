"""Browse A02 requirements, their STEP evidence, and related operation and control cards."""

import re
from collections import defaultdict
from html import escape
from urllib.parse import quote

from report_data import REQUIREMENT_LABELS, control_for_display, criterion, explain_risk_reason


LINK_STATUS = {
    'matched': 'Привязано', 'ambiguous': 'Несколько кандидатов', 'unmatched': 'Грань не найдена',
    'uncovered': 'Требование A02 не задано', 'unknown': 'Грань не сохранена',
}
LEGACY_FACES = re.compile(r'^Грани\s+((?:#\d+)(?:\s*,\s*#\d+)*)\.')


def text(value):
    return escape(str(value if value is not None else ''), quote=True)


def displayed_faces(ids):
    return ', '.join(f'#{face}' for face in ids if isinstance(face, int) and not isinstance(face, bool))


def links(result):
    cards = result.get('cards') or []
    machining = defaultdict(list)
    for op in cards:
        if op.get('code') != 'OP80':
            for element in op.get('elements') or []:
                machining[element].append({
                    'code': op.get('code'), 'number': op.get('number'), 'name': op.get('name'),
                    'machine': op.get('machine'), 'workplace': op.get('workplace'),
                    'status': op.get('status_text'), 'state': op.get('status'),
                    'reason': explain_risk_reason(op.get('reason') or ''), 'card': op.get('card'),
                    'setup': op.get('setup'), 'sketch': op.get('sketch'),
                    'steps': [{key: step.get(key) for key in ('code', 'action', 'tooling', 'mode')}
                              for step in (op.get('transitions') or [])],
                })
    control = control_for_display(cards) if cards else None
    checks = {}
    if control:
        for check in control.get('controls') or []:
            checks[check.get('id'), check.get('element')] = {
                'criterion': check.get('criterion'), 'instrument': check.get('instrument'),
                'method': check.get('method'), 'note': check.get('note'),
                'station': control.get('machine'), 'status': control.get('control_status_text') or control.get('status_text'),
                'operation': operation_name(control), 'card': control.get('card'), 'parameter': check.get('parameter'),
            }
    return machining, checks


def operation_name(op):
    return ' / '.join(value for value in (op.get('number'), op.get('code')) if value and value != '—') or op.get('name') or ''


def operation_anchor(op):
    return f'operation-{op["number"]}-{op["code"]}'


def feature_geometry(feature):
    state = feature.get('status') or 'unknown'
    faces = displayed_faces(feature.get('step_ids') or [])
    if state == 'matched' and not faces:
        state = 'unknown'
    candidates = [displayed_faces(group) for group in (feature.get('candidates') or []) if isinstance(group, list)]
    return {'state': state, 'faces': faces if state in {'matched', 'uncovered'} else '',
            'candidates': [group for group in candidates if group], 'evidence': feature.get('evidence') or '',
            'question': feature.get('question') or ''}


def workflow_record(result_links, element, geometry, requirement):
    machining, checks = result_links
    key = requirement.get('id') or ''
    return {'element': element, 'requirement': requirement, 'geometry': geometry,
            'operations': machining.get(element, []), 'control': checks.get((key, element))}


def build(result, geometry):
    """Keep every A02 row and every detected feature in a portable saved report."""
    result_links = links(result)
    output = []
    for element, feature in (geometry.get('elements') or {}).items():
        evidence = feature_geometry(feature)
        for row in feature.get('requirements') or [{}]:
            parameter = row.get('parameter', '')
            coordinates = ', '.join(f'{axis.upper()} {row[f"{axis}_mm"]}' for axis in 'xyz' if row.get(f'{axis}_mm'))
            req = {'id': row.get('requirement_id'), 'label': REQUIREMENT_LABELS.get(parameter, parameter.replace('_', ' ')),
                   'limit': criterion(row) if row else '', 'instrument': row.get('measurement_id'),
                   'locator': row.get('locator'), 'coordinates': f'{coordinates} мм' if coordinates else '',
                   'note': row.get('note')}
            output.append(workflow_record(result_links, element, evidence, req))
    return output


def legacy_rows(result):
    """Use recorded evidence only when the original geometry is unavailable."""
    result_links = links(result)
    features = {}
    requests = {}
    trace = {}
    projection = result.get('diagram_data') or {}
    for element, item in (projection.get('elements') or {}).items():
        features[element] = feature_geometry({'status': 'matched', 'step_ids': item.get('step_ids'),
                                              'evidence': ' · '.join(item.get('measurements') or [])})
        for req in item.get('requirements') or []:
            requests[(req.get('id'), element)] = {**req, 'limit': ' · базы '.join(
                value for value in (req.get('limit'), req.get('bases')) if value)}

    for row in result.get('chain') or []:
        parts = (row.get('requirement') or '').split(' · ', 2)
        if len(parts) != 3:
            continue
        req, element, parameter = parts
        source = row.get('geometry') or ''
        recorded = LEGACY_FACES.match(source)
        features.setdefault(element, {
            'state': 'matched' if recorded else 'unknown', 'faces': recorded[1] if recorded else '', 'candidates': [],
            'evidence': source[recorded.end():].strip() if recorded else '', 'question': '' if recorded else source,
        })
        requests.setdefault((req, element), {'id': req, 'label': parameter.replace('_', ' ')})
        trace[req, element] = {key: row.get(key) for key in ('operation', 'tool', 'control')}

    for (req, element), check in result_links[1].items():
        if req and element:
            requests.setdefault((req, element), {'id': req, 'label': (check.get('parameter') or '').replace('_', ' '),
                                                 'limit': check.get('criterion'), 'instrument': check.get('instrument')})

    return [{**workflow_record(result_links, element, features.get(element, feature_geometry({})), req),
             'legacy': trace.get((ident, element))} for (ident, element), req in requests.items()]


def tag(value, warning=False):
    return f'<span class="tag{" alert" if warning else ""}">{text(value)}</span>' if value else ''


def joined(*values):
    return ' · '.join(value for value in values if value)


def notes(*values):
    return ''.join(f'<span>{text(value)}</span>' for value in values if value)


def operation_and_tools(operations, operation_rows):
    if not operations:
        return '<strong>Операция не назначена</strong>', ''
    route, expanded = [], []
    for operation in operations:
        name = operation_name(operation)
        description = operation.get('name') if name != operation.get('name') else ''
        row_id = operation_rows.get((operation.get('number'), operation.get('code')))
        anchor = f'<a href="#{quote(row_id, safe="")}">{text(name)}</a>' if row_id else text(name)
        tooling = list(dict.fromkeys(step['tooling'] for step in operation['steps']
                                     if step.get('tooling') and step['tooling'] != '—'))
        workplace = operation.get('machine') or 'Рабочее место не назначено'
        assignment = joined(workplace, ' / '.join(tooling))
        state = operation.get('state')
        operation_status = tag(operation.get('status'), True) if state in {'blocked', 'waiting', 'review'} else ''
        route.append(f'<div class="dt-entry"><strong>{anchor}</strong> {operation_status}'
                     f'{notes(description)}<p class="dt-assignment">{text(assignment)}</p></div>')
        details = []
        for step in operation['steps']:
            heading = joined(step.get('code'), step.get('action'), step.get('tooling'))
            mode = step.get('mode')
            details.append(f'<li><strong>{text(heading)}</strong><span>{text(mode)}</span></li>')
        reason = operation.get('reason') if operation.get('state') in {'blocked', 'waiting', 'review'} else ''
        if details or reason or operation.get('setup'):
            expanded.append(f'<section><h4>{text(joined(name, workplace))}</h4>{notes(operation.get("setup"), reason)}'
                            f'<ul>{"".join(details)}</ul></section>')
    details = (f'<details class="dt-details"><summary>Переходы, оснастка и режимы</summary>{"".join(expanded)}</details>'
               if expanded else '')
    return ''.join(route), details


def requirement_card(index, row, active, operation_rows, inspection_rows):
    req, geometry = row['requirement'], row['geometry']
    state = geometry['state']
    control = row.get('control') or {}
    request_title = req.get('id') or 'Требование A02 не задано'
    request = f'<strong>{text(joined(request_title, req.get("label")))}</strong>{notes(req.get("limit"))}'
    binding = tag(LINK_STATUS.get(state, LINK_STATUS['unknown']), True) if state != 'matched' else ''
    geometry_title = f'<strong class="dt-faces">{text(geometry["faces"])}</strong>' if geometry['faces'] else ''
    if not geometry_title and geometry['candidates']:
        geometry_title = f'<strong>{text(" / ".join(geometry["candidates"]))}</strong>'
    step = (f'{geometry_title}{binding}'
            f'{notes(geometry["evidence"] if state in {"matched", "uncovered"} else "", geometry["question"])}')
    operations, details = operation_and_tools(row['operations'], operation_rows)
    legacy = row.get('legacy') or {}
    if not row['operations'] and legacy.get('operation'):
        operations = f'<strong>{text(legacy["operation"])}</strong>{notes(legacy.get("tool"))}'
    if control:
        where = joined(control.get('instrument'), control.get('station'))
        limit = control.get('criterion') or req.get('limit') or 'Критерий уточняется'
        inspection = inspection_rows.get((req.get('id'), row['element']))
        card = control.get('card') or 'Карта техконтроля'
        link = f'<a href="#inspection-{inspection}">{text(card)}</a>' if inspection is not None else text(card)
        planned = control.get('status') == 'План контроля рассчитан'
        check = (f'<strong>{text(joined(where, limit))}</strong>'
                 f'{notes(control.get("method"))}<p class="dt-inspection">{link}'
                 f'{tag(control.get("status"), not planned)}</p>')
    elif legacy.get('control'):
        check = f'<strong>{text(legacy["control"])}</strong>{notes("Запись сохранённого отчёта")}'
    else:
        requested = f"Прибор в A02 · {req['instrument']}" if req.get('instrument') else ''
        check = f'<strong>Проверка не рассчитана</strong>{notes(req.get("limit"), requested)}'
    nodes = [('Требование', request), ('Геометрия STEP', step), ('Операции элемента', operations),
             ('Техконтроль', check)]
    items = ''.join(f'<div><dt>{text(label)}</dt><dd>{body}</dd></div>' for label, body in nodes)
    extra = ''.join(f'<span>{text(value)}</span>' for value in (req.get('locator'), req.get('coordinates'), req.get('note')) if value)
    source = f'<p class="dt-source">{extra}</p>' if extra else ''
    return (f'<div class="dt-record" data-thread-row="{index}" data-thread-element="{text(row["element"])}"'
            f'{"" if active else " hidden"}><dl class="dt-trace">{items}</dl>{source}{details}</div>')


STYLE = '''<style>
.digital-thread{--detail-columns:repeat(2,minmax(0,1fr));--detail-gap:16px}
.digital-thread .dt-workspace{display:grid;gap:var(--detail-gap);--viewer-plot-height:clamp(185px,21vw,250px)}
.digital-thread .dt-toolbar{display:grid;grid-template-columns:var(--detail-columns);gap:var(--detail-gap);margin:0 0 var(--detail-gap)}
.digital-thread .dt-field{display:grid;gap:4px;min-width:0}
.digital-thread .dt-field label{font-size:14px;font-weight:600;color:var(--muted)}
.digital-thread .dt-toolbar select,.digital-thread .dt-toolbar button{min-height:40px}
.digital-thread .dt-toolbar select{padding:8px 10px;text-overflow:ellipsis;font-size:14px}
.digital-thread .dt-problem{grid-column:1/-1;justify-self:start}
.digital-thread .dt-current{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.digital-thread .dt-projection,.digital-thread .dt-model,.digital-thread .dt-records{min-width:0}
.digital-thread .dt-projection .pd-body{grid-template-columns:1fr}
.digital-thread .dt-trace{display:grid;grid-template-columns:var(--detail-columns);gap:var(--detail-gap);margin:0}
.digital-thread .dt-trace>div{padding:12px 15px;border:1px solid var(--line);border-radius:var(--radius-control);background:var(--wash)}
.digital-thread .dt-trace dt{font-size:13px;font-weight:600;color:var(--muted);margin-bottom:4px}
.digital-thread .dt-trace dd{margin:0;min-width:0;overflow-wrap:anywhere}
.digital-thread .dt-trace dd strong{font-weight:600}
.digital-thread .dt-trace dd span:not(.tag){display:block;font-size:14px;color:var(--muted)}
.digital-thread .dt-trace .tag{margin-block:2px;white-space:normal}
.digital-thread .dt-entry+.dt-entry{margin-top:8px}
.digital-thread .dt-assignment,.digital-thread .dt-faces{font-size:14px;font-variant-numeric:tabular-nums;margin-top:1px}
.digital-thread .dt-inspection{display:flex;flex-wrap:wrap;align-items:baseline;gap:3px 8px;margin-top:3px;font-size:13px}
.digital-thread .dt-source{display:flex;flex-wrap:wrap;gap:3px 14px;color:var(--muted);font-size:12px;margin:7px 0}
.digital-thread .dt-details{border:1px solid var(--line);border-radius:var(--radius-control,8px);padding:8px 11px;margin:8px 0}
.digital-thread .dt-details section{margin-top:10px;font-size:13px}
.digital-thread .dt-details h4{margin:0;color:var(--sea)}
.digital-thread .dt-details ul{margin:6px 0;padding-left:17px}
.digital-thread .dt-details span{display:block;color:var(--muted);white-space:pre-line}
.digital-thread .dt-status{color:var(--muted);font-size:13px;overflow-wrap:anywhere}
@media(min-width:861px){
  .digital-thread .dt-workspace.with-pair{grid-template-columns:var(--detail-columns);grid-template-areas:"projection model" "records records"}
  .digital-thread .with-pair .dt-projection{grid-area:projection}
  .digital-thread .with-pair .dt-model{grid-area:model}
  .digital-thread .with-pair .dt-records{grid-area:records}
  .digital-thread .with-pair :is(.part-3d,.part-diagram){height:100%}
}
@media(max-width:580px){.digital-thread{--detail-columns:minmax(0,1fr)}}
</style>'''


SCRIPT = '''<script>
(() => {
    const root = document.currentScript.previousElementSibling;
    const toolbar = root.querySelector('.dt-toolbar');
    const element = root.querySelector('.dt-element');
    const requirement = root.querySelector('.dt-requirement');
    const entries = [...root.querySelectorAll('.dt-record')];
    const options = [...requirement.options].map(option => ({value:option.value, label:option.textContent, element:option.dataset.element}));
    const status = root.querySelector('.dt-current');
    const lastRequirement = new Map();
    let activeElement = element.value;

    function show() {
        entries.forEach(entry => {entry.hidden = entry.dataset.threadRow !== requirement.value;});
        lastRequirement.set(activeElement, requirement.value);
        status.textContent = [activeElement, requirement.selectedOptions[0]?.textContent].filter(Boolean).join(' · ');
    }
    function update(key, chosen = lastRequirement.get(key)) {
        const filtered = options.filter(option => option.element === key);
        if (!filtered.length) return false;
        activeElement = element.value = key;
        requirement.replaceChildren(...filtered.map(option => new Option(option.label, option.value)));
        if (filtered.some(option => option.value === chosen)) requirement.value = chosen;
        show();
        return true;
    }
    function broadcast() {
        root.dispatchEvent(new CustomEvent('feature-picked', {bubbles:true, detail:activeElement}));
    }
    update(activeElement, requirement.value);
    toolbar.hidden = false;
    element.addEventListener('change', () => {if (update(element.value)) broadcast();});
    requirement.addEventListener('change', show);
    const problems = root.querySelector('.dt-problem');
    problems?.addEventListener('click', () => {
        if (update(problems.dataset.element, problems.dataset.row)) broadcast();
    });
    document.addEventListener('feature-picked', event => {
        if (typeof event.detail === 'string' && event.detail !== activeElement) update(event.detail);
    });
    document.addEventListener('DOMContentLoaded', broadcast, {once:true});
})();
</script>'''


def render(result, *, model='', projection=''):
    """Render the active requirements-to-control chain as offline HTML."""
    rows = result.get('digital_thread') or legacy_rows(result)
    if not rows:
        return ''
    by_element = {}
    problems = []
    requirement_options = []
    for index, row in enumerate(rows):
        element = row['element']
        state = row['geometry']['state']
        by_element.setdefault(element, state)
        if state != 'matched':
            problems.append(index)
        req = row['requirement']
        label = joined(req.get('id') or 'Без требования A02', req.get('label'))
        requirement_options.append((index, element, label))
    drawing_data = result.get('diagram_data') or result.get('sketch_data') or {}
    target = (drawing_data.get('target') or {}).get('id')
    active = next((index for index, row in enumerate(rows) if target == row['element'] and row['geometry']['state'] == 'matched'),
                  next((index for index, row in enumerate(rows) if row['geometry']['state'] == 'matched'), 0))
    element_options = ''.join(f'<option value="{text(key)}"{" selected" if key == rows[active]["element"] else ""}>'
                              f'{text(joined(key, LINK_STATUS.get(state, LINK_STATUS["unknown"]) if state != "matched" else ""))}</option>'
                              for key, state in by_element.items())
    choices = ''.join(f'<option value="{index}" data-element="{text(element)}"{" selected" if index == active else ""}>'
                      f'{text(label)}</option>' for index, element, label in requirement_options)
    source = next((result['sources'][key].get('file') for key in ('A02', 'requirements') if key in (result.get('sources') or {})), '')
    source_label = f'<span class="dt-status">{text(source)}</span>' if source else ''
    first_problem = ''
    if problems:
        index = problems[0]
        first_problem = (f'<button type="button" class="button dt-problem" data-element="{text(rows[index]["element"])}" '
                         f'data-row="{index}">Проверить привязку · {text(rows[index]["element"])}</button>')
    cards = result.get('cards') or []
    operation_rows = {(op['number'], op['code']): operation_anchor(op) for op in cards}
    control = control_for_display(cards) if cards else None
    inspection_rows = {(check.get('id'), check.get('element')): index
                       for index, check in enumerate((control or {}).get('controls') or [])}
    records = ''.join(requirement_card(index, row, index == active, operation_rows, inspection_rows)
                      for index, row in enumerate(rows))
    model_view = f'<div class="dt-model" id="model-3d">{model}</div>' if model else ''
    drawing = f'<div class="dt-projection" id="top-view">{projection}</div>' if projection else ''
    return f'''{STYLE}<section class="panel digital-thread" id="chain">
<div class="panel-heading"><h2>Требования и операции</h2>{source_label}</div>
<div class="dt-toolbar" hidden>
<div class="dt-field"><label for="thread-element">Элемент детали</label><select class="dt-element" id="thread-element">{element_options}</select></div>
<div class="dt-field"><label for="thread-requirement">Требование</label><select class="dt-requirement" id="thread-requirement">{choices}</select></div>{first_problem}</div>
<noscript><p class="fine">Для выбора элемента включите JavaScript.</p></noscript>
<span class="dt-current" role="status"></span>
<div class="dt-workspace{' with-pair' if drawing and model_view else ''}">
{drawing}<div class="dt-records">{records}</div>{model_view}</div>
</section>{SCRIPT}'''
