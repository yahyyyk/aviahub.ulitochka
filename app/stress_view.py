"""Display independent stress scenarios next to the route they were calculated from."""

from stress_test import PERTURBATIONS
from views import button, e, section, status, table


OUTCOMES = {
    'ready': ('Маршрут выполним', ''),
    'review': ('Требуется согласование', 'alert'),
    'blocked': ('Маршрут остановлен', 'blocked'),
}


def stress_form(token, run_id, machines, settings):
    if not machines:
        return ''
    chosen = settings.get('machine_id')
    options = ''.join(f'<option value="{e(machine)}"{" selected" if chosen == machine else ""}>{e(machine)}</option>'
                      for machine in machines)
    fields = [f'<label class="form-field">Станок<select name="machine_id">{options}</select></label>']
    for key, label, unit, maximum in PERTURBATIONS:
        step = '1' if key == 'extra_warnings' else 'any'
        value = settings.get(key, '0')
        fields.append(f'<label class="form-field">{e(label)}, +{e(unit)}'
                      f'<input type="number" name="{e(key)}" min="0" max="{maximum}" step="{step}" value="{e(value)}"></label>')
    return f'''<details class="calculation-option"{' open' if settings else ''}><summary>Смоделировать изменение показаний</summary>
<p class="section-copy">Приложение пересчитает прогноз и маршрут с заданными прибавками. Исходная телеметрия и карты сохраняются.</p>
<form action="/result/{e(run_id)}/stress-test#stress-test" method="post">
<input type="hidden" name="token" value="{e(token)}"><div class="form-grid">{''.join(fields)}</div>
<div class="upload-footer"><button class="button primary" type="submit" data-busy-copy="Идёт проверка сценария…">Пересчитать сценарий</button><span class="runstate" role="status"></span></div>
</form></details>'''


def scenario_card(scenario):
    label, tone = OUTCOMES[scenario['state']]
    result = f'<p class="notice critical">{e(scenario["stop"])}</p>' if scenario['stop'] else ''
    excluded = ', '.join(scenario['excluded'])
    if excluded:
        result += f'<p class="fine">Дополнительно исключены {e(excluded)}. Операций обработки со сменой места или статуса – {e(scenario["affected"])}.</p>'
    simulation = scenario['telemetry']
    if simulation:
        before, after = (f'{100 * simulation[key]:.2f}%'.replace('.', ',') for key in ('risk_before', 'risk_after'))
        result += f'<p class="section-copy">Модельный прогноз {e(before)} → {e(after)} на 24 часа.</p>'
        result += table(('Показатель', 'Исходное значение', 'В сценарии'), [
            [e(row['label']), e(f'{row["before"]:g} {row["unit"]}'), e(f'{row["after"]:g} {row["unit"]}')]
            for row in simulation['readings']])
    if scenario['changes']:
        result += table(('Операция', 'Было', 'Стало', 'Почему'),
                        [[e(change[key]) for key in ('operation', 'before', 'after', 'why')] for change in scenario['changes']])
    else:
        result += '<p class="fine">Назначения и статусы операций сохранились.</p>'
    return f'''<details class="calculation-option"{' open' if simulation else ''}>
<summary>{e(scenario['label'])} <span class="stress-outcome">{status(label, tone)}</span></summary>{result}</details>'''


def render(audit, *, form='', simulation=None, error='', has_json=False):
    if audit is None:
        return ''
    scenarios = audit['scenarios']
    cards = ''.join(scenario_card(item) for item in scenarios)
    if not cards:
        cards = '<p class="notice">Для испытания доступности нужен маршрут с назначенным рабочим местом. Сначала устраните причину остановки исходного маршрута.</p>'
    failure = f'<p class="notice" role="alert">{e(error)}</p>' if error else ''
    what_if = scenario_card(simulation) if simulation else ''
    download = f'<div class="upload-footer">{button("stress-test.json", "Скачать сценарии JSON")}</div>' if has_json else ''
    copy = ('<p class="section-copy">Каждое испытание пересчитывает маршрут по тем же ограничениям цеха. '
            'Разверните строку, чтобы увидеть изменения по операциям.</p>')
    return section('stress-test', 'Стресс-тест маршрута', f'{copy}{cards}{failure}{form}{what_if}{download}')
