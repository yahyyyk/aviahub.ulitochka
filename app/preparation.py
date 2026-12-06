"""Prepare A04 and A07 rules, STEP geometry and the A08/A09 forecast."""

import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from time import perf_counter

import forecast
import geometry
import inputs


SCHEMA = 1
ARTIFACTS = {
    'norms': 'norms.json',
    'geometry': 'inputs-and-geometry.json',
    'forecast': 'forecast.json',
}
CODE_FILES = tuple(Path(module.__file__).resolve() for module in (inputs, geometry, forecast)) + (Path(__file__).resolve(),)


def _digest(data):
    return sha256(data).hexdigest()


def _code_hashes():
    return {path.name: _digest(path.read_bytes()) for path in CODE_FILES}


LOADED_CODE = _code_hashes()


def _source_hashes(sources):
    return {code: source['sha256'] + (':' + source['normalization_sha256'] if 'normalization_sha256' in source else '')
            for code, source in sources.items() if code != 'A10_03'}


def _fingerprint(sources, moment):
    signature = {
        'schema': SCHEMA,
        'inputs': _source_hashes(sources),
        'moment': moment.isoformat(),
        'source_names': {code: sources[code]['file'] for code in ('A04', 'A07_01', 'A07_02')},
        'loaded_code': LOADED_CODE,
        'disk_code': _code_hashes(),
    }
    return _digest(json.dumps(signature, sort_keys=True).encode('utf-8'))


def _measure(role, *args):
    start = perf_counter()
    value = role(*args)
    return value, round(perf_counter() - start, 6)


def _invalid_constant(value):
    raise ValueError(f'Некорректное число JSON: {value}')


def _read_artifact(path, expected):
    data = path.read_bytes()
    if _digest(data) != expected:
        raise ValueError(f'Контрольная сумма {path.name} изменилась')
    payload = json.loads(data, parse_constant=_invalid_constant)
    if not isinstance(payload, dict):
        raise ValueError(f'Ожидается объект JSON в {path.name}')
    return payload


def _validate_artifacts(norms, context, risk, requirements, sources, moment):
    moment_text = moment.isoformat()
    inspected = context['geometry']
    expected = {row['requirement_id']: row for row in requirements}
    cached = {row['requirement_id']: row for element in inspected['elements'].values() for row in element['requirements']}
    if cached != expected or _source_hashes(context['sources']) != _source_hashes(sources):
        raise ValueError('Геометрия ссылается на другой входной комплект')
    if context['job']['moment'] != moment_text or risk['moment'] != moment_text or risk['horizon_hours'] != 24:
        raise ValueError('Момент или горизонт прогноза отличается')
    if len(inspected['dimensions_mm']) != 3 or len(inspected['bounds_mm']) != 3 or not isinstance(inspected['questions'], list):
        raise ValueError('Неполная сводка геометрии')
    if (len(norms['rules']) != 17 or any(not row['id'] or not row['text'] for row in norms['rules'])
            or not {'cards', 'forecast', 'fields'} <= norms['forms'].keys()):
        raise ValueError('Неполные нормативы или формы')
    if (set(risk['risks']) != set(forecast.MACHINES) or not risk['validation'] or not isinstance(risk['notes'], list)
            or any(not {'machine_id', 'risk', 'observed_at', 'features'} <= row.keys() for row in risk['risks'].values())):
        raise ValueError('Неполная сводка прогноза')
    return inspected


def _reuse(previous_file, fingerprint, requirements, sources, moment):
    if previous_file is None:
        return None, 'Исходный расчёт', None
    previous_file = Path(previous_file)
    if previous_file.name != 'documentation.json':
        return None, 'Предыдущий отчёт не лежит рядом с результатами ролей', None
    try:
        previous = json.loads(previous_file.read_bytes(), parse_constant=_invalid_constant)
        old_sources = previous['sources']
        if _source_hashes(old_sources) != _source_hashes(sources):
            return None, 'Изменились входные файлы подготовки', None
        old_update = old_sources.get('A10_03', {}).get('sha256')
        new_update = sources.get('A10_03', {}).get('sha256')
        if old_update == new_update:
            return None, 'Файл доступности A10_03 прежний', None
        metadata = previous.get('preparation', {})
        if metadata.get('schema') != SCHEMA or metadata.get('fingerprint') != fingerprint:
            return None, 'Предыдущие результаты подготовлены другой версией или без контрольных сумм', None
        checksums = metadata['artifact_sha256']
        cached = {key: _read_artifact(previous_file.with_name(name), checksums[name]) for key, name in ARTIFACTS.items()}
        inspected = _validate_artifacts(cached['norms'], cached['geometry'], cached['forecast'], requirements, sources, moment)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return None, f'Предыдущие результаты не прошли проверку: {error}', None
    return (cached['norms'], inspected, cached['forecast']), 'Изменился только вход A10_03', previous_file.parent.name


def prepare(files, requirements, moment, sources, previous_path=None):
    """Return the three results and measured preparation provenance."""
    start = perf_counter()
    fingerprint, fingerprint_seconds = _measure(_fingerprint, sources, moment)
    (cached, reason, previous_run_id), cache_seconds = _measure(_reuse, previous_path, fingerprint, requirements, sources, moment)
    roles = {role: {'status': 'reused', 'elapsed_seconds': None} for role in ARTIFACTS}
    status = 'reused'
    compute_seconds = 0.0
    if cached is None:
        status = 'fresh'
        computation_start = perf_counter()
        with ThreadPoolExecutor(max_workers=3) as executor:
            jobs = {
                'norms': executor.submit(_measure, inputs.norms, files['A04'], files['A07_01'], files['A07_02']),
                'geometry': executor.submit(_measure, geometry.analyze, files['STEP'], requirements),
                'forecast': executor.submit(_measure, forecast.analyze, files['A08'], files['A09'], moment, files['A10_01']),
            }
            computed = {role: job.result() for role, job in jobs.items()}
        cached = tuple(computed[role][0] for role in ARTIFACTS)
        roles = {role: {'status': 'fresh', 'elapsed_seconds': duration} for role, (_, duration) in computed.items()}
        compute_seconds = round(perf_counter() - computation_start, 6)
    norms, inspected, risk = cached
    inspected['source'] = sources['STEP']['path']
    info = {
        'schema': SCHEMA, 'fingerprint': fingerprint, 'status': status, 'reason': reason, 'roles': roles,
        'elapsed_seconds': round(perf_counter() - start, 6), 'previous_run_id': previous_run_id,
        'phases_seconds': {'fingerprint': fingerprint_seconds, 'cache_check': cache_seconds, 'compute': compute_seconds},
    }
    return norms, inspected, risk, info


def record_artifacts(info, directory):
    """Seal the sidecar checksums after the result files have been staged."""
    return {**info, 'artifact_sha256': {name: _digest((directory / name).read_bytes()) for name in ARTIFACTS.values()}}
