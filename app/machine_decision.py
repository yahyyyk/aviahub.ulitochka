"""Show actual eligibility checks and risk scores for one calculated operation."""

from html import escape

from report_data import explain_risk_reason

STATIONS = ('M01', 'M02', 'M03')
WORKSHOP_OPS = {'OP10', 'OP20', 'OP25', 'OP30', 'OP40', 'OP50', 'OP60', 'OP70', 'OP75'}


def station_card(op, machine, risks):
    if machine not in op['candidates']:
        state = 'Исключён'
        css = 'excluded'
        why = op['rejections'].get(machine, 'Станок не прошёл проверки применимости')
        risk = ''
    else:
        risk = f'<p class="md-score">{escape(risks.get(machine, "—"))} <small>прогноз отказа за 24 ч</small></p>'
        if op['machine'] == machine:
            state = 'На решение технолога' if op['status'] == 'review' else 'Назначен'
            css = 'review' if op['status'] == 'review' else 'selected'
            why = explain_risk_reason(op['reason'])
        else:
            state, css = 'Допустим', 'allowed'
            why = 'Проверки оборудования, инструмента, оснастки и режимов пройдены.'
    return f'''<article class="md-station {css}"><div class="md-station-head"><strong>{machine}</strong><span>{escape(state)}</span></div>
{risk}<p class="md-explain">{escape(why)}</p></article>'''


def access_detail(evidence):
    if not evidence:
        return ''
    rows = ''.join(f'<div><dt>{escape(row["name"])} <small>{escape(row["source"])}</small></dt>'
                   f'<dd>{escape(row["detail"])}</dd></div>' for row in evidence['checks'])
    return f'''<details class="md-access"><summary>Доступ к поверхности и проверка установа</summary>
<p>{escape(evidence['setup'])}</p><dl>{rows}</dl>
<p class="md-access-question"><strong>Подтверждение технолога.</strong> {escape(evidence['question'])}</p></details>'''


def operation_detail(op, risks, active, evidence):
    identity = escape(op['number'], quote=True)
    panes = ''.join(station_card(op, machine, risks) for machine in STATIONS)
    notice = ''
    if op['status'] in {'blocked', 'waiting'}:
        notice = f'<p class="md-stop">{escape(op["status_text"])}. {escape(op["reason"])}</p>'
    return f'<div data-md-detail="{identity}" {"" if active else "hidden"}>{notice}<div class="md-grid">{panes}</div>{access_detail(evidence)}</div>'


def render(result):
    ops = [op for op in result['cards'] if op['code'] in WORKSHOP_OPS]
    if not ops:
        return ''
    focus = next((op for op in ops if op['status'] == 'blocked'), None)
    focus = focus or next((op for op in ops if op['code'] == 'OP60'), ops[0])
    options = ''.join(f'<option value="{escape(op["number"])}" {"selected" if op is focus else ""}>'
                      f'{escape(op["number"])} / {escape(op["code"])} · {escape(op["name"])}</option>' for op in ops)
    risks = {row['machine']: row['risk_text'] for row in result['forecast_view']['rows']}
    access = result.get('engineering_access', {})
    details = ''.join(operation_detail(op, risks, op is focus, access.get(op['key'])) for op in ops)
    return f'''<style>
.md-panel {{ color: var(--ink); }}
.md-select {{ display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: center; gap: 12px; margin: 14px 0; }}
.md-select select {{ width: auto; max-width: 100%; }}
.md-grid {{ display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 9px; }}
.md-station {{ background: var(--wash); border: 1px solid var(--line); border-radius: var(--radius-control); padding: 12px; min-width: 0; }}
.md-station.selected {{ background: #e4f6ed; border-color: #9dcfba; }}
.md-station.excluded {{ background: #f7f3f0; border-color: #e7ddd4; }}
.md-station.review {{ background: #fff0dc; border-color: #eacba8; }}
.md-station-head {{ display: flex; flex-wrap: wrap; gap: 5px 9px; align-items: baseline; margin-bottom: 5px; }}
.md-station-head strong {{ font-weight: 700; font-size: 19px; font-variant-numeric: tabular-nums; }}
.md-station-head span {{ color: var(--muted); font-size: 13px; font-weight: 650; }}
.md-explain, .md-stop {{ font-size: 13px; overflow-wrap: anywhere; }}
.md-explain {{ color: #325251; }}
.md-stop {{ margin: 0 0 9px; padding: 8px; background: var(--red-bg); color: #822823; border-radius: var(--radius-control); }}
.md-score {{ font: 700 17px/1.2 var(--sans); font-variant-numeric: tabular-nums; margin-bottom: 6px; }}
.md-score small {{ color: var(--muted); font: 12px/1.3 var(--sans); }}
.md-access {{ border-top: 1px solid var(--line); margin-top: 12px; padding-top: 9px; font-size: 13px; overflow-wrap: anywhere; }}
.md-access dl {{ margin: 8px 0; }}
.md-access dl div {{ border-top: 1px solid var(--line); padding: 6px 0; }}
.md-access dt {{ font-weight: 650; }}
.md-access dt small {{ color: var(--muted); font-weight: 400; }}
.md-access dd {{ margin: 2px 0 0; }}
.md-access-question {{ background: var(--warning-bg); border-radius: var(--radius-control); padding: 8px; }}
@media (max-width: 760px) {{ .md-grid, .md-select {{ grid-template-columns: 1fr; gap: 7px; }} }}
</style>
<section class="md-panel"><h2>Проверка станка для операции</h2>
<p class="section-copy">Сначала проверяются доступность и технологическая применимость. Риск сравнивается среди допустимых вариантов.</p>
<label class="md-select">Операция <select data-md-select>{options}</select></label>
<div aria-live="polite">{details}</div></section>
<script>(()=>{{
const panel=document.currentScript.previousElementSibling;
const select=panel.querySelector('[data-md-select]');
select.addEventListener('change',()=>{{
    panel.querySelectorAll('[data-md-detail]').forEach(item=>item.hidden=item.dataset.mdDetail!==select.value);
}});
}})();</script>'''
