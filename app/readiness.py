"""Run the NP-01 demonstration checks without writing to saved outputs."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter


def _read(directory, filename='documentation.json'):
    return json.loads((directory / filename).read_text(encoding='utf-8'))


def _require(condition, detail):
    if not condition:
        raise ValueError(detail)


def _check_pdfs(directory, filenames):
    for filename in filenames:
        data = (directory / filename).read_bytes()
        _require(data.startswith(b'%PDF-') and data.rstrip().endswith(b'%%EOF') and b'startxref' in data[-128:],
                 f'{filename} не содержит полного PDF')


def _baseline(main, directory):
    path = main.scenario('np01', directory)
    run = _read(path)
    geometry = _read(path, 'inputs-and-geometry.json')['geometry']
    hole = geometry['elements']['H04']
    _require(run['job']['part_id'] == 'NP-01' and not run['stop'] and geometry['dimensions_mm'] == [104, 68, 16],
             'Габариты STEP или статус исходного маршрута расходятся с проверочным комплектом NP-01')
    _require(hole['status'] == 'matched' and hole['kind'] == 'hole' and hole['through']
             and (hole['x'], hole['y'], hole['diameter']) == (88, 56, 10) and 1477 in hole['step_ids']
             and any(row['requirement_id'] == 'RQ-25' for row in hole['requirements']),
             'RQ-25 должен быть привязан к сквозной цилиндрической грани H04 #1477 на оси (88, 56)')
    op = next((card for card in run['cards'] if card['code'] == 'OP60'), None)
    _require(op and op['number'] == '070' and op['machine'] == 'M01' and 'H04' in op['elements']
             and any(row['code'] == 'P60A' and 'T05' in row['tooling'] and 'RES_REAM' in row['mode']
                     for row in op['transitions']),
             'Для H04 ожидается операция 070 / OP60 на M01 с переходом P60A, развёрткой T05 и режимом RES_REAM')
    controls = [row for card in run['cards'] if card['code'] == 'OP80' for row in card['controls']]
    _require(any(row['id'] == 'RQ-25' and row['element'] == 'H04'
                 and row['criterion'] == '10,000–10,015 мм' and row['instrument'] == 'INS-04' for row in controls),
             'ОК-ТК должна содержать пределы 10,000–10,015 мм и нутромер INS-04')
    chain = next((row for row in run['chain'] if row['requirement'].startswith('RQ-25 ')), None)
    _require(chain and '#1477' in chain['geometry'] and '070 / OP60 · M01' in chain['operation']
             and 'T05' in chain['tool'] and 'INS-04' in chain['control'],
             'В отчёте отсутствует сквозная трассировка RQ-25 от геометрии до контроля')
    _check_pdfs(path, ('cards.pdf', 'control.pdf', 'forecast.pdf', 'sketch.pdf'))
    return 'RQ-25 → H04 #1477 → 070 / OP60, M01, T05 → INS-04. Карты, прогноз и эскиз сформированы в PDF.'


def _replay(main, directory):
    path = main.scenario('np01-after', directory)
    run = _read(path)
    _require(run['previous_run_id'] == 'np01' and not run['stop']
             and [(row['machine_id'], row['available'], row['scenario']) for row in run['availability']]
             == [('M01', 'no', 'TEST')], 'Повтор должен использовать исходный NP-01 и учебное отключение M01')
    changes = _read(path, 'comparison.json')['changes']
    replacements = [row for row in changes if ' / OP15 ' not in row['operation']]
    transfers = [row for row in changes if ' / OP15 ' in row['operation']]
    _require(len(replacements) == 8 and len(transfers) == 1
             and all(' · M01 · ' in row['before'] and ' · M02 · ' in row['after'] for row in replacements)
             and 'M01 → Q01' in transfers[0]['before'] and 'M02 → Q01' in transfers[0]['after']
             and all(card['machine'] != 'M01' for card in run['cards']),
             'Ожидаются восемь замен M01 на M02 и перемещение на контроль с M02')
    preparation = run['preparation']
    _require(preparation['status'] == 'reused' and preparation['previous_run_id'] == 'np01'
             and all(preparation['roles'][role]['status'] == 'reused' for role in ('norms', 'geometry', 'forecast')),
             'Повтор должен переиспользовать нормативы, геометрию и прогноз из исходного NP-01')
    _check_pdfs(path, ('cards.pdf', 'control.pdf', 'forecast.pdf', 'sketch.pdf'))
    return 'Восемь назначений M01 → M02, одно изменённое перемещение. Нормативы, геометрия и прогноз переиспользованы.'


def _blocked(main, directory):
    override = directory / 'Учебное_отключение_M01_M02.csv'
    override.write_text('machine_id,available,scenario,note\n'
                        'M01,no,TEST,Проверка остановки маршрута\n'
                        'M02,no,TEST,Проверка остановки маршрута\n', encoding='utf-8')
    path = directory / 'np01-blocked'
    files = main.inputs.locate(main.PARTS / 'NP-01', main.COMMON, availability=override)
    run = main.run(files, path, directory / 'np01')
    first, *waiting = run['cards']
    _require(first['number'] == '010' and first['code'] == 'OP10' and first['status'] == 'blocked'
             and run['stop'].startswith('Остановлено на 010 / OP10')
             and all(card['machine'] is None for card in run['cards'])
             and waiting and all(card['status'] == 'waiting' for card in waiting),
             'При исключении M01 и M02 ожидается остановка на 010 / OP10 и ожидание всех следующих операций')
    _check_pdfs(path, ('cards.pdf', 'control.pdf', 'forecast.pdf'))
    return 'При отключении M01 и M02 маршрут остановился на 010 / OP10. Рабочие места не назначены.'


def _error_detail(error):
    return f'{type(error).__name__} · {error}' if str(error) else type(error).__name__


def check():
    """Return the outcome of three live, isolated demo runs."""
    started = perf_counter()
    checks = []
    steps = (('Исходный маршрут NP-01 и карты', _baseline),
             ('Замена M01 на M02', _replay),
             ('Остановка маршрута без замены', _blocked))
    try:
        import main

        with TemporaryDirectory(prefix='cnc-readiness-') as name:
            directory = Path(name)
            for label, test in steps:
                if checks and checks[0]['status'] == 'fail':
                    checks.append({'label': label, 'status': 'skipped', 'detail': 'Сначала нужен исходный прогон NP-01.'})
                    continue
                try:
                    detail = test(main, directory)
                except Exception as error:
                    checks.append({'label': label, 'status': 'fail', 'detail': _error_detail(error)})
                else:
                    checks.append({'label': label, 'status': 'pass', 'detail': detail})
    except Exception as error:
        checks.append({'label': 'Временная среда проверки', 'status': 'fail', 'detail': _error_detail(error)})
    return {'ok': all(row['status'] == 'pass' for row in checks), 'checks': checks,
            'elapsed_seconds': round(perf_counter() - started, 3)}
