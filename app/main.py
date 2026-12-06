"""One entry point for the six roles and the local workshop interface."""

import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from hashlib import sha256
from os.path import relpath
from pathlib import Path
from urllib.parse import quote
from zipfile import BadZipFile

import inputs
from blind_operations import CATALOG_FILE, LABEL as TRAINING_LABEL, SOURCE as TRAINING_SOURCE, training_catalogs

PROJECT = Path(__file__).resolve().parent.parent
DATA = PROJECT / 'data'
OUTPUT = PROJECT / 'output'
COMMON = DATA / 'common'
TRAINING = PROJECT / CATALOG_FILE
PARTS = DATA / 'parts'
SCENARIOS = DATA / 'scenarios'
DEMO_NAMES = {'np01': 'NP-01 · стартовый комплект', 'np01-after': 'NP-01 · учебное отключение M01'}
DEMO_BASELINES = {'np01-after': 'np01'}
if (PARTS / 'NP-K').is_dir():
    DEMO_NAMES.update({'npk-before': 'NP-K · доступность исходная', 'npk-after': 'NP-K · M01 исключён'})
    DEMO_BASELINES['npk-after'] = 'npk-before'
DEMO_UPDATES = {'np01-after': 'NP-01_Учебное_изменение_доступности.csv',
                'npk-after': '!A10_03_Доступность_оборудования.csv'}
TEST_PARTS = {'syn-01': 'Ключ', 'syn-02': 'Кольцо', 'syn-03': 'Сфера', 'syn-04': 'Пружина', 'syn-05': 'Вилка'}
TEST_PARTS = {code: name for code, name in TEST_PARTS.items() if (PARTS / code.upper()).is_dir()}
DEMO_NAMES.update({code: f'{code.upper()} · {name}' for code, name in TEST_PARTS.items()})
ARTIFACTS = {'report.html', 'cards.pdf', 'cards.docx', 'control.pdf', 'forecast.pdf', 'sketch.pdf', 'questions.txt', 'inputs-and-geometry.json',
             'norms.json', 'forecast.json', 'route.json', 'transitions.json', 'documentation.json', 'comparison.json',
             'llm-audit.json', 'stress-test.json'}


def as_json(value):
    return json.dumps(value, ensure_ascii=False, indent=2, default=lambda x: x.isoformat(), allow_nan=False) + '\n'


def validate_comparison(old_sources, new_sources):
    old = {code: source['sha256'] for code, source in old_sources.items() if code != 'A10_03'}
    new = {code: source['sha256'] for code, source in new_sources.items() if code != 'A10_03'}
    if old != new:
        raise ValueError('Для сравнения доступности повторно используйте те же STEP, A02, A03, телеметрию и справочники')


def compare_runs(previous, current):
    old = {op['key']: op for op in previous['cards']}
    new = {op['key']: op for op in current['cards']}
    changes = []
    for key in dict.fromkeys((*operation_order(previous), *operation_order(current))):
        before, after = old.get(key), new.get(key)
        signature = lambda op: None if op is None else (op['machine'], op['status'], op['setup'], op['transitions'], op.get('transfer'), op['number'])
        if signature(before) == signature(after):
            continue
        label = after or before
        why = after['reason'] if after else 'Перемещение больше не требуется при новом назначении рабочих мест.'
        if after and before and before['machine'] != after['machine'] and before['machine']:
            rejected = after.get('rejections', {}).get(before['machine'])
            if rejected and rejected not in why:
                why = f'{before["machine"]}: {rejected}. {why}'
        if after and before and before.get('transfer') != after.get('transfer'):
            why = f'Изменилось рабочее место связанной операции. {why}'
        if after and before and before['machine'] == after['machine'] and before['setup'] != after['setup']:
            why += f' Установ после пересчёта: {after["setup"]}'
        changes.append({'operation': f'{label["number"]} / {label["code"]} · {label["name"]}',
                        'before': operation_summary(before), 'after': operation_summary(after), 'why': why})
    availability = [f'{item["machine_id"]}: {"доступен" if item["available"] == "yes" else "исключён"} · {item["note"]}'
                    for item in current['availability']]
    return {'availability': availability, 'changes': changes, 'stop': current['stop']}


def operation_order(result):
    return (op['key'] for op in result['cards'])


def operation_summary(op):
    if op is None:
        return 'Операции в этой версии нет'
    if op.get('transfer'):
        endpoints = ' → '.join(op['transfer'])
        return f'{op["number"]} · {op["machine"]} · {endpoints} · {op["status_text"]}'
    transitions = ', '.join(f'{row["code"]} {row["tooling"]}' for row in op['transitions'])
    return f'{op["number"]} · {op["machine"] or "—"} · {op["status_text"]}' + (f' · {transitions}' if transitions else '')


def load_catalogs(files):
    catalogs = {key: inputs.csv_rows(files[code], code) for key, code in inputs.CATALOG.items()}
    return training_catalogs(catalogs, files[TRAINING_SOURCE]) if TRAINING_SOURCE in files else catalogs


def run(files, output, previous_path=None, demo_name=None, *, llm_client=None):
    catalogs = load_catalogs(files)
    availability = inputs.csv_rows(files['A10_03'], 'A10_03') if files['A10_03'] else []
    ids = {row['machine_id'] for row in catalogs['machines']}
    if any(row['machine_id'] not in ids or row['available'] not in {'yes', 'no'} for row in availability):
        raise ValueError('A10_03: ожидаются известные ID оборудования и значения yes/no')
    if len({row['machine_id'] for row in availability}) != len(availability):
        raise ValueError('A10_03: повторяется ID оборудования')
    output = output.resolve()
    if output.exists():
        raise ValueError(f'Папка результата уже существует: {output}. Укажите новый путь.')
    sources = inputs.manifest(files, PROJECT)
    previous_file = resolve_previous(previous_path) if previous_path else None
    previous = None
    if previous_file:
        with previous_file.open(encoding='utf-8') as file:
            previous = json.load(file)
        if demo_name in DEMO_BASELINES and not matches_baseline(previous, DEMO_BASELINES[demo_name]):
            raise ValueError(f'Выберите исходный прогон «{DEMO_NAMES[DEMO_BASELINES[demo_name]]}»')
        validate_comparison(previous['sources'], sources)

    def calculate(parsed, rules, *, clean=False):
        used_sources = {code: dict(source) for code, source in sources.items()}
        for code in rules:
            used_sources[code]['normalization_sha256'] = sha256(as_json(parsed[code]).encode()).hexdigest()
        return calculate_result(files, parsed['A03'], parsed['A02'], used_sources, catalogs,
                                availability, previous, previous_file, demo_name, clean=clean)

    saved_rules = previous.get('input_rules', {}) if previous else {}
    if llm_client is not None:
        from llm_flow import run_assisted

        computed, rules, journal = run_assisted(llm_client, files, saved_rules, previous is not None, calculate)
        computed[0]['llm'] = journal
    else:
        rules = saved_rules
        if rules:
            from llm_flow import read_saved

            parsed = read_saved(files, rules)
        else:
            parsed = {'A02': inputs.csv_rows(files['A02'], 'A02'), 'A03': inputs.assignment(files['A03'])}
        computed = calculate(parsed, rules)
    if rules:
        computed[0]['input_rules'] = rules
    result, _, _, norms_data, geometry_data, forecast_data, _ = computed
    add_analysis(result, files, geometry_data, norms_data, forecast_data, catalogs)
    publish(computed, output)
    return result


def add_analysis(result, files, geometry, norms, forecast, catalogs):
    from digital_thread import build as build_thread
    from engineering_access import build as build_access
    from part_3d import load as load_3d
    from route_analytics import read_telemetry
    from stress_test import analyze as stress_test

    result['part_3d'] = load_3d(files['STEP'])
    result['digital_thread'] = build_thread(result, geometry)
    result['engineering_access'] = build_access(result, geometry, catalogs)
    result['recent_telemetry'] = read_telemetry(files, result['job']['moment'])
    result['stress_test'] = stress_test(result, geometry, norms, forecast, catalogs)
    result['stress_test_file'] = 'stress-test.json'
    result['editable_cards'] = 'cards.docx'


def calculate_result(files, job, requirements, sources, catalogs, availability, previous, previous_file, demo_name, *, clean=False):
    from planning import analyze as plan
    from preparation import prepare
    from report_data import build_result

    if {r['part_id'] for r in requirements} != {job['part_id']}:
        raise ValueError('Обозначение детали должно совпадать в A02 и A03')
    values = [r['requirement_id'] for r in requirements]
    if not all(values) or len(values) != len(set(values)):
        raise ValueError('A02: пустые или повторяющиеся идентификаторы')
    reuse_from = None if clean else previous_file
    norms_data, geometry_data, forecast_data, preparation = prepare(files, requirements, job['moment'], sources, reuse_from)
    if previous and preparation['status'] == 'reused' and previous['preparation'].get('status') == 'fresh':
        preparation['baseline_elapsed_seconds'] = previous['preparation'].get('elapsed_seconds')
    route, transitions = plan(job, geometry_data, forecast_data, catalogs, availability, norms_data)
    result = build_result(job, sources, requirements, availability, norms_data, geometry_data, forecast_data, route, transitions)
    result['label'] = DEMO_NAMES[demo_name] if demo_name else job['part_id']
    if TRAINING_SOURCE in sources:
        result['workshop'] = TRAINING_LABEL
        result['label'] += f' · {TRAINING_LABEL}'
    result['demo_scenario'] = demo_name
    result['previous_run_id'] = previous_file.parent.name if previous_file and previous_file.name == 'documentation.json' else None
    result['diff'] = compare_runs(previous, result) if previous is not None else None
    return result, route, transitions, norms_data, geometry_data, forecast_data, preparation


def publish(computed, output):
    from documents import cards_pdf, control_pdf, forecast_pdf, sketch_pdf
    from editable_documents import write as write_editable_cards
    from preparation import record_artifacts
    from views import result_page

    result, route, transitions, norms_data, geometry_data, forecast_data, preparation = computed
    output.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(dir=output.parent, prefix='.расчёт-'))
    try:
        cards_pdf(staged / 'cards.pdf', result)
        write_editable_cards(staged / result['editable_cards'], result)
        result['control_file'] = 'control.pdf'
        control_pdf(staged / result['control_file'], result)
        forecast_pdf(staged / 'forecast.pdf', result)
        if result.get('sketch_data'):
            sketch_pdf(staged / result['sketch_file'], result)
        for path, data in {
            'norms.json': norms_data,
            'inputs-and-geometry.json': {'job': result['job'], 'sources': result['sources'], 'geometry': geometry_data},
            'forecast.json': forecast_data, 'route.json': route, 'transitions.json': transitions,
            'stress-test.json': result['stress_test'],
            **({'comparison.json': result['diff']} if result['diff'] is not None else {}),
            **({'llm-audit.json': result['llm']} if 'llm' in result else {}),
        }.items():
            (staged / path).write_text(as_json(data), encoding='utf-8')
        result['preparation'] = record_artifacts(preparation, staged)
        result['_saved_at'] = datetime.now(timezone.utc).isoformat()
        (staged / 'documentation.json').write_text(as_json(result), encoding='utf-8')
        questions = ''.join(f'{i}. {item}\n' for i, item in enumerate(result['questions'], start=1))
        (staged / 'questions.txt').write_text(questions or 'Вопросов технологу нет.\n', encoding='utf-8')
        reports_home = '#content'
        if output.resolve().is_relative_to(PROJECT):
            reports_home = quote(relpath(PROJECT / 'index.html', output.resolve()))
        (staged / 'report.html').write_text(result_page(result, offline_home=reports_home), encoding='utf-8')
        staged.rename(output)
    finally:
        if staged.exists():
            shutil.rmtree(staged)


def resolve_previous(path):
    return path / 'documentation.json' if path.is_dir() else path


def matches_baseline(result, demo_name):
    # Older saved reports can be recognized by their built-in label.
    return (result.get('demo_scenario') in {None, demo_name}
            and result.get('label') == DEMO_NAMES[demo_name]
            and result.get('availability') == [])


def scenario(name, output_root=OUTPUT, *, destination=None, baseline=None):
    output = destination or output_root / name
    baseline_name = DEMO_BASELINES.get(name)
    previous = (baseline or output_root / baseline_name) if baseline_name else None
    if previous and not resolve_previous(previous).is_file():
        raise ValueError(f'Сначала рассчитайте исходный прогон «{DEMO_NAMES[baseline_name]}»')
    update = inputs.choose(SCENARIOS, DEMO_UPDATES[name]) if baseline_name else None
    directory = name.upper() if name in TEST_PARTS else 'NP-K' if name.startswith('npk-') else 'NP-01'
    files = inputs.locate(PARTS / directory, COMMON, availability=update)
    run(files, output, previous, demo_name=name)
    return output


def parser():
    cli = argparse.ArgumentParser(description='Маршрут под замену · учебный процесс изготовления деталей')
    modes = cli.add_subparsers(dest='command', required=True)
    modes.add_parser('check', help='проверить готовность к защите в трёх временных прогонах')
    demo = modes.add_parser('demo', help='выполнить демонстрационный прогон')
    demo.add_argument('scenario', choices=DEMO_NAMES)
    demo.add_argument('--output-root', type=Path, default=OUTPUT)
    serve = modes.add_parser('serve', help='локальный интерфейс на 127.0.0.1')
    serve.add_argument('--port', type=int, default=8766, help='0 выбирает свободный локальный порт')
    serve.add_argument('--host', choices=('127.0.0.1', '0.0.0.0'), default='127.0.0.1',
                       help='адрес прослушивания, 0.0.0.0 используется внутри контейнера')
    serve.add_argument('--open', action='store_true', help='открыть интерфейс в браузере')
    serve.add_argument('--output-root', type=Path, default=OUTPUT)
    single = modes.add_parser('run', help='обработать комплект из папки или из отдельных файлов')
    for option in ('part-dir', 'step', 'requirements', 'assignment', 'readings', 'availability', 'compare'):
        single.add_argument('--' + option, type=Path)
    single.add_argument('--common', type=Path, default=COMMON)
    single.add_argument('--training-shop', action='store_true', help='добавить синтетическую оснастку для глухих отверстий')
    single.add_argument('--output', type=Path, required=True)
    single.add_argument('--llm', action='store_true', help='включить разбор входов и проверку результата внешней моделью')
    return cli


def main():
    args = parser().parse_args()
    try:
        if args.command == 'check':
            from readiness import check
            result = check()
            statuses = {'pass': 'ПРОЙДЕНО', 'fail': 'ОШИБКА', 'skipped': 'ПРОПУЩЕНО'}
            for row in result['checks']:
                print(f"{statuses[row['status']]} · {row['label']} — {row['detail']}")
            return 0 if result['ok'] else 2
        if args.command == 'serve':
            from server import serve
            serve(args.port, args.output_root.resolve(), args.open, host=args.host)
            return 0
        if args.command == 'demo':
            output = scenario(args.scenario, args.output_root)
        else:
            files = inputs.locate(args.part_dir, args.common, args.step, args.requirements, args.assignment,
                                  args.readings, args.availability)
            if args.training_shop:
                files[TRAINING_SOURCE] = TRAINING
            output = args.output.resolve()
            from llm_client import Client

            run(files, output, args.compare, llm_client=Client.from_env() if args.llm else None)
        print(output.resolve() / 'report.html')
        return 0
    except (ValueError, KeyError, OSError, ImportError, BadZipFile) as error:
        print(f'Не удалось выполнить расчёт. {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
