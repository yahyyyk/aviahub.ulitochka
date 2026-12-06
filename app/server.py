"""Local interface for the CLI pipeline, bound to loopback by default."""

import csv
import json
import logging
import mimetypes
import re
import secrets
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from time import monotonic
from unicodedata import normalize
from webbrowser import open_new_tab
from urllib.parse import parse_qs, unquote, urlsplit
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import inputs
from archive import WORKSPACE_ID, WorkspaceArchive
from llm_client import Client, configured
import views
from vibration_dat import MAX_DAT_BYTES

UPLOAD_LIMIT = 12 * 1024 * 1024
CLIENT_TIMEOUT_S = 15
UPLOADS = {'step': ('model', {'.step', '.stp'}), 'a02': ('requirements', {'.csv', '.xlsx'}),
           'a03': ('assignment', {'.docx', '.xlsx'}), 'readings': ('readings', {'.csv'}),
           'availability': ('availability', {'.csv'})}
VALID_RUN = re.compile(r'(?:np01(?:-after|-blocked)?|npk-before|npk-after|run-[a-f0-9]{16})')
VALID_VIBRATION = re.compile(r'[a-f0-9]{16}')


def serve(port, output, open_browser=False, *, host='127.0.0.1'):
    from main import (ARTIFACTS, COMMON, DEMO_BASELINES, DEMO_NAMES, PARTS, PROJECT, TEST_PARTS, TRAINING, TRAINING_SOURCE,
                      add_analysis, as_json, load_catalogs, matches_baseline, run, scenario)

    token = secrets.token_urlsafe(24)
    document_jobs = Lock()
    vibration_results = output / 'vibration'
    workspace_archive = WorkspaceArchive(output, project=PROJECT)

    def all_saved_runs():
        reports = []
        for path in output.glob('*/documentation.json'):
            run_id = path.parent.name
            if not VALID_RUN.fullmatch(run_id) or path.parent.is_symlink() or path.is_symlink():
                continue
            try:
                updated = path.stat().st_mtime
                with path.open(encoding='utf-8') as file:
                    metadata = json.load(file)
            except (ValueError, OSError):
                continue
            if isinstance(metadata, dict) and isinstance(metadata.get('label'), str):
                metadata.setdefault('_saved_at', datetime.fromtimestamp(updated, timezone.utc).isoformat())
                reports.append((updated, run_id, metadata))
        return {run_id: metadata for _, run_id, metadata in sorted(reports, key=lambda report: report[0], reverse=True)}

    def saved_runs(archived=None):
        if archived is None:
            archived = workspace_archive.snapshot()[0]
        return {run_id: data for run_id, data in all_saved_runs().items() if run_id not in archived}

    def launcher(error=''):
        archived, archive = workspace_archive.snapshot()
        runs = saved_runs(archived)
        return views.launcher(token, [(key, data['label']) for key, data in runs.items()], error, runs=runs,
                              llm_available=configured(), archive=archive)

    def demo_previous(name, explicit, saved):
        baseline_name = DEMO_BASELINES.get(name)
        if not baseline_name:
            if explicit:
                raise ValueError('У исходного прогона нет предыдущей версии')
            return None
        matching = [key for key, data in saved.items() if matches_baseline(data, baseline_name)]
        if explicit and (not VALID_RUN.fullmatch(explicit) or explicit not in matching):
            raise ValueError(f'Выберите исходный прогон «{DEMO_NAMES[baseline_name]}»')
        if not matching:
            raise ValueError(f'Сначала рассчитайте исходный прогон «{DEMO_NAMES[baseline_name]}»')
        return output / (explicit or matching[0])

    def saved_inputs(data):
        files = {'A10_01': None, 'A10_03': None}
        allowed = {"STEP", "A02", "A03", "A04", "A07_01", "A07_02", "A08", "A09", "A10_01", "A10_03", *inputs.CATALOG.values()}
        for code, source in data['sources'].items():
            if code not in allowed and code != TRAINING_SOURCE:
                raise ValueError(f'Неизвестный вход {code}')
            if code == 'A10_03':
                continue
            path = (PROJECT / source['path']).resolve()
            if code == TRAINING_SOURCE and path != TRAINING.resolve():
                raise ValueError('Учебный цех должен использовать встроенный синтетический справочник')
            if not (path.is_relative_to(PROJECT) or path.is_relative_to(output)) or not path.is_file():
                raise ValueError('Подключите исходный комплект через форму, чтобы пересчитать доступность')
            files[code] = path
        if allowed - files.keys():
            raise ValueError('Исходные файлы сохранённого прогона указаны не полностью')
        return files

    def read_baseline(run_id):
        if not VALID_RUN.fullmatch(run_id):
            raise ValueError('Укажите сохранённый прогон')
        if workspace_archive.contains(run_id):
            raise ValueError('Восстановите деталь из архива, чтобы открыть или пересчитать её маршрут')
        baseline = output / run_id
        file = baseline / 'documentation.json'
        if baseline.is_symlink() or file.is_symlink() or not file.is_file():
            raise ValueError('Указанный прогон не найден')
        with file.open(encoding='utf-8') as data_file:
            data = json.load(data_file)
        if not isinstance(data, dict):
            raise ValueError('Отчёт выбранного прогона повреждён')
        data.setdefault('_saved_at', datetime.fromtimestamp(file.stat().st_mtime, timezone.utc).isoformat())
        return baseline, data

    def equipment(data, files):
        catalog = inputs.csv_rows(files['A05_01'], 'A05_01')
        overrides = {r['machine_id']: r['available'] == 'yes' for r in data['availability']}
        machines = {}
        for row in catalog:
            key = row['machine_id']
            operations = set(filter(None, row['operation_ids'].split('|')))
            if operations == {'OP80'}:
                category = 'control'
            elif operations == {'OP15'}:
                category = 'transport'
            elif operations - {'OP15', 'OP80'}:
                category = 'machine'
            else:
                category = 'support'
            default_available = row['available'] == 'yes'
            machines[key] = {'model': row['model'], 'equipment_type': row['equipment_type'], 'category': category,
                             'available': overrides.get(key, default_available), 'default_available': default_available}
        return machines

    def adjust_availability(fields):
        if fields.get('token') != [token]:
            raise ValueError('Обновите страницу и повторите пересчёт')
        previous_ids = fields.get('previous', [])
        if len(previous_ids) != 1:
            raise ValueError('Укажите сохранённый прогон')
        baseline, data = read_baseline(previous_ids[0])
        files = saved_inputs(data)
        machines = equipment(data, files)
        excluded = set(fields.get('unavailable', []))
        if not excluded <= machines.keys():
            raise ValueError('Доступность можно менять у оборудования из списка')
        requested = {key: key not in excluded for key in machines}
        changed = {key: available for key, available in requested.items() if available != machines[key]['available']}
        if not changed:
            return baseline, '#recalculate'
        rows = [row for row in data['availability'] if row['machine_id'] not in changed]
        rows += [dict(machine_id=key, available='yes' if flag else 'no', scenario='UI',
                      note='Изменено вручную') for key, flag in changed.items() if flag != machines[key]['default_available']]
        run_id = f'run-{secrets.token_hex(8)}'
        files['A10_03'] = None
        change = None
        if rows:
            updates = output / 'updates' / run_id
            updates.mkdir(parents=True)
            change = updates / 'A10_03_Доступность_оборудования.csv'
        destination = output / run_id
        try:
            if change is not None:
                fieldnames = list(dict.fromkeys((*inputs.FIELDS['A10_03'].split(), *(key for row in rows for key in row))))
                with change.open('w', encoding='utf-8', newline='') as file:
                    writer = csv.DictWriter(file, fieldnames=fieldnames)
                    writer.writeheader()
                    writer.writerows(rows)
                files['A10_03'] = change
            run(files, destination, baseline)
        except Exception:
            if change is not None:
                change.unlink(missing_ok=True)
                change.parent.rmdir()
            raise
        return destination, '#diff'

    def apply_condition(fields):
        if 'token' not in fields or fields['token'].get_payload(decode=True) != token.encode():
            raise ValueError('Обновите страницу и повторите пересчёт')
        prior = fields['previous'].get_payload(decode=True) if 'previous' in fields else None
        baseline, data = read_baseline((prior or b'').decode('utf-8'))
        files = saved_inputs(data)
        field = fields.get('availability')
        name = field.get_filename() if field else None
        name = Path(name.replace('\\', '/')).name if name else ''
        if Path(name).suffix.lower() != '.csv' or any(ord(char) < 32 for char in name):
            raise ValueError('Загрузите файл доступности оборудования в формате CSV')
        content = field.get_payload(decode=True)
        if not content or len(content) > UPLOAD_LIMIT:
            raise ValueError('Файл доступности должен быть непустым и занимать не более 12 МБ')
        run_id = f'run-{secrets.token_hex(8)}'
        updates = output / 'updates' / run_id
        updates.mkdir(parents=True)
        change = updates / name
        destination = output / run_id
        try:
            change.write_bytes(content)
            files['A10_03'] = change
            run(files, destination, baseline)
        except Exception:
            change.unlink(missing_ok=True)
            updates.rmdir()
            raise
        return destination

    def append_diagram(data, context):
        if 'diagram_data' in data:
            return
        from report_data import diagram_for

        try:
            data['diagram_data'] = diagram_for(data['cards'], context['geometry'])
        except (KeyError, TypeError, ValueError):
            pass

    def checked_json(directory, data, name):
        path = directory / name
        if path.is_symlink():
            raise ValueError('Ожидался файл из сохранённого прогона.')
        content = path.read_bytes()
        fingerprint = data.get('preparation', {}).get('artifact_sha256', {}).get(name)
        if fingerprint and sha256(content).hexdigest() != fingerprint:
            raise ValueError(f'Файл сохранённого прогона изменён: {name}')
        return json.loads(content)

    def analysis_inputs(directory, data, files=None, context=None):
        files = files or saved_inputs(data)
        for code, path in files.items():
            if path is not None and sha256(path.read_bytes()).hexdigest() != data['sources'][code]['sha256']:
                raise ValueError(f'Вход {code} изменился после расчёта. Загрузите комплект повторно.')
        geometry = (context or checked_json(directory, data, 'inputs-and-geometry.json'))['geometry']
        return (geometry, checked_json(directory, data, 'norms.json'), checked_json(directory, data, 'forecast.json'),
                load_catalogs(files))

    def enrich_saved(directory, data, *, files=None, context=None):
        data.setdefault('editable_cards', 'cards.docx')
        if 'stress_test' in data and 'engineering_access' in data:
            return
        try:
            files = files or saved_inputs(data)
            geometry, norms, forecast, catalogs = analysis_inputs(directory, data, files, context)
            if 'stress_test' in data:
                from engineering_access import build

                data['engineering_access'] = build(data, geometry, catalogs)
            else:
                add_analysis(data, files, geometry, norms, forecast, catalogs)
        except (OSError, ValueError, KeyError, TypeError):
            # A legacy report still has its original cards when the source files are unavailable.
            return

    def package(run_id):
        directory, data = read_baseline(run_id)
        context_file = directory / 'inputs-and-geometry.json'
        if not (directory / 'report.html').is_file() or context_file.is_symlink() or not context_file.is_file():
            raise ValueError('В сохранённом прогоне отсутствуют файлы отчёта')
        context = checked_json(directory, data, 'inputs-and-geometry.json')
        append_diagram(data, context)
        enrich_saved(directory, data, context=context)
        for document in (data, context):
            for source in document['sources'].values():
                source['path'] = source['file']
        context['geometry']['source'] = context['sources']['STEP']['file']
        context_bytes = as_json(context).encode('utf-8')
        checksums = data.get('preparation', {}).get('artifact_sha256', {})
        if 'inputs-and-geometry.json' in checksums:
            checksums['inputs-and-geometry.json'] = sha256(context_bytes).hexdigest()
        legacy_control = saved_control(data)
        content = BytesIO()
        exported = {'report.html', 'documentation.json', 'inputs-and-geometry.json'}
        with ZipFile(content, 'w', compression=ZIP_DEFLATED) as archive:
            if not (directory / 'cards.docx').is_file():
                from editable_documents import render

                archive.writestr('cards.docx', render(data))
                exported.add('cards.docx')
            if 'stress_test' in data and not (directory / 'stress-test.json').is_file():
                archive.writestr('stress-test.json', as_json(data['stress_test']))
                exported.add('stress-test.json')
            if legacy_control is not None:
                data['control_file'] = 'control.pdf'
                archive.writestr('control.pdf', legacy_control)
                exported.add('control.pdf')
            archive.writestr('report.html', views.result_page(data, packaged=True))
            archive.writestr('documentation.json', as_json(data))
            archive.writestr('inputs-and-geometry.json', context_bytes)
            for name in sorted(ARTIFACTS - exported):
                path = directory / name
                if path.is_file() and not path.is_symlink():
                    archive.write(path, name)
        return content.getvalue()

    def saved_control(data):
        if not any(op['controls'] and 'control_status_text' not in op for op in data['cards']):
            return None
        from documents import control_pdf

        pdf = BytesIO()
        with document_jobs:
            control_pdf(pdf, data)
        return pdf.getvalue()

    def report(file, run_id, *, settings=None):
        metadata = file.with_name('documentation.json')
        if metadata.is_symlink() or file.is_symlink():
            raise ValueError('Ожидался файл из сохранённого прогона.')
        try:
            with metadata.open(encoding='utf-8') as data_file:
                data = json.load(data_file)
            updated = metadata.stat().st_mtime
        except (ValueError, OSError):
            return file.read_bytes()
        data.setdefault('_saved_at', datetime.fromtimestamp(updated, timezone.utc).isoformat())
        context = None
        if 'stress_test' not in data or 'diagram_data' not in data:
            try:
                context = checked_json(file.parent, data, 'inputs-and-geometry.json')
                append_diagram(data, context)
            except (OSError, ValueError):
                pass
        enrich_saved(file.parent, data, context=context)
        try:
            files = saved_inputs(data)
            machines = equipment(data, files)
        except (ValueError, KeyError, OSError):
            return views.result_page(data, online=True)
        controls = views.recalculate_panel(token, run_id, machines)
        form, simulated, failure = '', None, ''
        if 'stress_test' in data:
            from stress_test import evaluate, perturb
            from stress_view import stress_form

            try:
                forecast = checked_json(file.parent, data, 'forecast.json')
                machines = [key for key, row in forecast['risks'].items() if row['risk'] is not None]
                form = stress_form(token, run_id, machines, settings or {})
                if settings is not None:
                    geometry, norms, forecast, catalogs = analysis_inputs(file.parent, data, files, context)
                    amended, effect = perturb(forecast, settings)
                    simulated = evaluate(data, geometry, norms, amended, catalogs, 'telemetry',
                                         f'{effect["machine_id"]}: изменение показаний', [], telemetry=effect)
            except (OSError, ValueError, KeyError, TypeError) as error:
                if settings is not None:
                    failure = str(error)
        return views.result_page(data, online=True, recalculate=controls, stress_form=form,
                                 stress_simulation=simulated, stress_error=failure, run_id=run_id)

    class RequestHandler(BaseHTTPRequestHandler):
        def redirect(self, location):
            self.send_response(303)
            self.send_header('Location', location)
            self.send_header('Content-Length', '0')
            self.end_headers()

        def output_data(self, code, body, content_type='text/html; charset=utf-8', download=None):
            if isinstance(body, str):
                body = body.encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cache-Control', 'no-store')
            if download:
                self.send_header('Content-Disposition', f'attachment; filename="{download}"')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = unquote(urlsplit(self.path).path)
            if path == '/healthz':
                self.output_data(200, 'ok\n', 'text/plain; charset=utf-8')
                return
            if path in {'/', '/index.html'}:
                self.output_data(200, launcher())
                return
            if path == '/vibration' or path.startswith('/vibration/'):
                self.vibration_report(path)
                return
            if path in {'/training', '/training.html'}:
                self.redirect('/#upload')
                return
            if path == '/guide':
                guide = PROJECT / 'docs' / 'Сценарий защиты.html'
                if guide.is_file():
                    body = guide.read_text(encoding='utf-8').replace('href="../output/', 'href="/result/')
                    self.output_data(200, body)
                    return
            parts = path.strip('/').split('/')
            if len(parts) == 3 and parts[0] == 'result' and workspace_archive.contains(parts[1]):
                self.send_error(404)
                return
            if len(parts) == 3 and parts[0] == 'result' and parts[2] == 'package.zip':
                try:
                    body = package(parts[1])
                except (ValueError, KeyError, OSError):
                    self.send_error(404)
                else:
                    self.output_data(200, body, 'application/zip', download=f'route-{parts[1]}.zip')
                return
            if (len(parts) == 3 and parts[0] == 'result' and VALID_RUN.fullmatch(parts[1])
                    and parts[2] in ARTIFACTS):
                file = output / parts[1] / parts[2]
                if file.parent.is_symlink() or file.is_symlink():
                    self.send_error(404)
                    return
                if parts[2] in {'cards.docx', 'stress-test.json'} and not file.is_file():
                    try:
                        directory, data = read_baseline(parts[1])
                        if parts[2] == 'cards.docx':
                            from editable_documents import render

                            payload = render(data)
                        else:
                            enrich_saved(directory, data)
                            payload = as_json(data['stress_test'])
                    except (ValueError, KeyError, OSError):
                        self.send_error(404)
                    else:
                        kind = mimetypes.guess_type(file.name)[0] or 'application/octet-stream'
                        self.output_data(200, payload, kind, download=file.name)
                    return
                if parts[2] == 'control.pdf':
                    try:
                        _, data = read_baseline(parts[1])
                        legacy_control = saved_control(data)
                    except (ValueError, KeyError, OSError):
                        self.send_error(404)
                        return
                    if legacy_control is not None:
                        self.output_data(200, legacy_control, 'application/pdf')
                        return
                if file.is_file():
                    mime, _ = mimetypes.guess_type(file.name)
                    if mime is None:
                        mime = 'application/octet-stream'
                    if mime.startswith('text/') or mime == 'application/json':
                        mime += '; charset=utf-8'
                    try:
                        body = report(file, parts[1]) if file.name == 'report.html' else file.read_bytes()
                    except (OSError, ValueError):
                        self.send_error(404)
                        return
                    self.output_data(200, body, mime)
                    return
            self.send_error(404)

        def do_POST(self):
            path = urlsplit(self.path).path
            if path == '/vibration':
                self.upload_vibration()
                return
            anchor = ''
            try:
                size = int(self.headers.get('Content-Length', '-1'))
                if not 0 <= size <= UPLOAD_LIMIT:
                    raise ValueError('Комплект должен занимать не более 12 МБ')
                body = self.rfile.read(size)
                if len(body) != size:
                    raise ValueError('Загрузка комплекта прервалась.')
                if path in {'/archive', '/restore'}:
                    fields = parse_qs(body.decode(), keep_blank_values=True, max_num_fields=2)
                    if fields.get('token') != [token]:
                        raise ValueError('Обновите страницу и повторите действие с архивом')
                    workspace_ids = fields.get('workspace_id', [])
                    if len(workspace_ids) != 1 or not WORKSPACE_ID.fullmatch(workspace_ids[0]):
                        raise ValueError('Укажите сохранённую деталь')
                    if path == '/archive':
                        workspace_archive.archive(workspace_ids[0], all_saved_runs)
                        self.redirect('/#parts')
                    else:
                        workspace_archive.restore(workspace_ids[0])
                        self.redirect('/#parts')
                    return
                stress_path = re.fullmatch(r'/result/([^/]+)/stress-test', path)
                if stress_path:
                    fields = parse_qs(body.decode(), keep_blank_values=True, max_num_fields=6)
                    if fields.pop('token', None) != [token] or any(len(values) != 1 for values in fields.values()):
                        raise ValueError('Обновите страницу и повторите проверку сценария')
                    run_id = stress_path.group(1)
                    directory, _ = read_baseline(run_id)
                    settings = {key: values[0] for key, values in fields.items()}
                    self.output_data(200, report(directory / 'report.html', run_id, settings=settings))
                    return
                if path.startswith('/demo/') or path == '/test-part':
                    fields = parse_qs(body.decode(), keep_blank_values=True)
                    if path == '/test-part':
                        name, = fields.get('part', [''])
                        if name not in TEST_PARTS:
                            raise ValueError('Выберите один из проверочных комплектов')
                    else:
                        name = path.removeprefix('/demo/')
                    if name not in DEMO_NAMES or fields.get('token') != [token]:
                        raise ValueError('Обновите страницу и повторите запуск')
                    previous_ids = fields.get('previous', [''])
                    if len(previous_ids) != 1:
                        raise ValueError('Укажите один исходный прогон')
                    saved = saved_runs()
                    if name.startswith('npk-') and not any(matches_baseline(data, 'np01') for data in saved.values()):
                        raise ValueError('Сначала рассчитайте стартовый комплект NP-01')
                    baseline = demo_previous(name, previous_ids[0], saved)
                    destination = output / f'run-{secrets.token_hex(8)}'
                    with document_jobs:
                        result = scenario(name, output, destination=destination, baseline=baseline)
                elif path == '/availability':
                    with document_jobs:
                        result, anchor = adjust_availability(parse_qs(body.decode(), keep_blank_values=True))
                elif path == '/condition':
                    with document_jobs:
                        result = apply_condition(self.multipart(body))
                elif path == '/upload':
                    with document_jobs:
                        result = self.upload(body)
                else:
                    self.send_error(404)
                    return
            except (ValueError, KeyError, OSError, ImportError, BadZipFile) as error:
                action = 'действие с архивом' if path in {'/archive', '/restore'} else 'расчёт'
                self.output_data(400, launcher(f'Не удалось выполнить {action}. {error}'))
                return
            self.redirect(f'/result/{result.name}/report.html{anchor}')

        def vibration_report(self, path):
            from vibration import CREST_ATTENTION_THRESHOLD
            from vibration_levels import TASK_PROFILE, resolve_scale, rms_level
            from vibration_view import render

            if path == '/vibration':
                values = parse_qs(urlsplit(self.path).query).get('route', [])
                route = self.vibration_route(values[0]) if len(values) == 1 else None
                self.output_data(200, render(token, route=route))
                return
            parts = path.split('/')
            if (len(parts) not in {3, 4} or not VALID_VIBRATION.fullmatch(parts[2])
                    or (len(parts) == 4 and parts[3] != 'metrics.csv')):
                self.send_error(404)
                return
            try:
                result = json.loads((vibration_results / f'{parts[2]}.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                self.send_error(404)
                return
            scale, fields, scale_error = None, {}, ''
            try:
                query = parse_qs(urlsplit(self.path).query, keep_blank_values=True, max_num_fields=8)
                for key in ('scale', 'warning', 'critical', 'confirmed'):
                    values = query.get(key, [])
                    if len(values) > 1:
                        raise ValueError('Передано несколько значений одного параметра зоны.')
                    if values:
                        fields[key] = values[0]
                if any(channel['metrics'] is not None for channel in result['channels'].values()):
                    fields.setdefault('scale', TASK_PROFILE)
                scale = resolve_scale(fields, result['band_hz'])
            except ValueError as error:
                scale_error = str(error)
            if len(parts) == 3:
                report = render(token, result, parts[2], self.vibration_route(result.get('route_id')),
                                scale=scale, scale_fields=fields, scale_error=scale_error)
                self.output_data(200, report)
                return
            if scale_error:
                self.send_error(400)
                return
            if not any(channel['windows'] for channel in result['channels'].values()):
                self.send_error(404)
                return
            buffer = StringIO()
            writer = csv.writer(buffer)
            writer.writerow(('file', 'channel', 'sample_rate_hz', 'period_source', 'sensitivity_mv_per_m_s2', 'low_hz', 'high_hz',
                             'start_s', 'end_s', 'rms_mm_s', 'peak_mm_s', 'crest_factor', 'partial_window',
                             'crest_attention_threshold', 'crest_above_threshold',
                             'rms_zone', 'rms_warning_mm_s', 'rms_critical_mm_s', 'rms_profile', 'rms_normal_mm_s'))
            filename = result['filename']
            if filename.lstrip().startswith(('=', '+', '-', '@')):
                filename = "'" + filename
            configured = scale or {}
            limits = tuple(configured.get(key) for key in ('warning', 'critical', 'profile', 'normal'))
            for name, channel in result['channels'].items():
                for row in channel['windows']:
                    crest = row['crest']
                    exceeds = crest > CREST_ATTENTION_THRESHOLD if crest is not None else ''
                    writer.writerow((filename, name, result['sample_rate_hz'], result['sample_period_source'],
                                     channel['sensitivity'], *result['band_hz'], row['start_s'], row['end_s'],
                                     row['rms'], row['peak'], crest, row['partial'], CREST_ATTENTION_THRESHOLD, exceeds,
                                     rms_level(row['rms'], scale), *limits))
            self.output_data(200, '\ufeff' + buffer.getvalue(), 'text/csv; charset=utf-8', download='vibration-metrics.csv')

        def vibration_route(self, route):
            if not isinstance(route, str) or not VALID_RUN.fullmatch(route):
                return None
            try:
                _, data = read_baseline(route)
            except (OSError, ValueError):
                return None
            return route if data.get('stress_test') else None

        def upload_vibration(self):
            from vibration import analyze

            try:
                if self.headers.get('X-Vibration-Token') != token:
                    raise ValueError('Обновите страницу и повторите загрузку.')
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= MAX_DAT_BYTES:
                    raise ValueError('Загрузите непустую запись DiSco DAT размером до 64 МиБ.')
                fields = parse_qs(urlsplit(self.path).query, max_num_fields=12)
                if any(len(values) != 1 for values in fields.values()):
                    raise ValueError('Передано несколько значений одного параметра.')
                params = {name: values[0] for name, values in fields.items()}
                route = self.vibration_route(params.pop('route', None))
                filename = Path(params.pop('filename', '').replace('\\', '/')).name
                if Path(filename).suffix.lower() != '.dat' or any(ord(char) < 32 for char in filename):
                    raise ValueError('Выберите файл с расширением .dat.')
                vibration_results.mkdir(parents=True, exist_ok=True)
                run_id = secrets.token_hex(8)
                with TemporaryDirectory(dir=vibration_results) as temporary:
                    recording = Path(temporary) / 'recording.dat'
                    with recording.open('wb') as stream:
                        remaining = size
                        while remaining:
                            chunk = self.rfile.read(min(remaining, 1024 * 1024))
                            if not chunk:
                                raise ValueError('Загрузка записи прервалась.')
                            stream.write(chunk)
                            remaining -= len(chunk)
                    result = analyze(recording, filename, params)
                    if route:
                        result['route_id'] = route
                    saved = Path(temporary) / 'result.json'
                    saved.write_text(as_json(result), encoding='utf-8')
                    saved.replace(vibration_results / f'{run_id}.json')
            except (ValueError, OverflowError, OSError) as error:
                error = 'Не удалось прочитать или сохранить запись.' if isinstance(error, OSError) else str(error)
                self.output_data(400, as_json({'error': error}), 'application/json; charset=utf-8')
                return
            self.output_data(201, as_json({'url': f'/vibration/{run_id}'}), 'application/json; charset=utf-8')

        def multipart(self, body):
            content_type = self.headers.get('Content-Type', '')
            message = BytesParser(policy=policy.default).parsebytes(
                f'Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n'.encode() + body)
            if not message.is_multipart():
                raise ValueError('Файлы должны быть загружены через форму')
            fields = {}
            for part in message.iter_parts():
                name = part.get_param('name', header='content-disposition')
                if name is None or name in fields:
                    raise ValueError('Форма содержит пропущенное или повторное поле')
                fields[name] = part
            return fields

        def upload(self, body):
            fields = self.multipart(body)
            if 'token' not in fields or fields['token'].get_payload(decode=True) != token.encode():
                raise ValueError('Обновите страницу и повторите запуск')
            client = Client.from_env() if 'llm' in fields and fields['llm'].get_payload(decode=True) == b'1' else None
            previous_id = fields['previous'].get_payload(decode=True).decode() if 'previous' in fields else ''
            training = 'training_shop' in fields and fields['training_shop'].get_payload(decode=True) == b'1'
            if previous_id:
                _, previous = read_baseline(previous_id)
                previous_training = TRAINING_SOURCE in previous['sources']
                if training and not previous_training:
                    raise ValueError('Для сравнения используйте прежний цех или запустите учебный расчёт без сравнения')
                training = previous_training
            run_id = f'run-{secrets.token_hex(8)}'
            files = {}
            incoming = output / 'uploads' / run_id
            for key, (basename, extensions) in UPLOADS.items():
                if key not in fields or not fields[key].get_filename():
                    if key in {'step', 'a02', 'a03'}:
                        raise ValueError('Загрузите STEP, A02 и A03')
                    continue
                uploaded = Path(fields[key].get_filename().replace('\\', '/'))
                suffix = uploaded.suffix.lower()
                if key == 'a03' and (client is not None or previous_id):
                    extensions = extensions | {'.txt'}
                if suffix not in extensions:
                    raise ValueError(f'{key}: ожидается {", ".join(sorted(extensions))}')
                name = uploaded.name
                used_names = {normalize('NFC', path.name).casefold() for path, _ in files.values()}
                if normalize('NFC', name).casefold() in used_names:
                    name = f'{basename}{suffix}'
                    number = 2
                    while name in used_names:
                        name = f'{basename}-{number}{suffix}'
                        number += 1
                files[key] = (incoming / name, fields[key].get_payload(decode=True))
            incoming.mkdir(parents=True)
            try:
                for path, data in files.values():
                    path.write_bytes(data)
                file_paths = {key: pair[0] for key, pair in files.items()}
                file_set = inputs.locate(None, COMMON, file_paths['step'], file_paths['a02'], file_paths['a03'],
                                         file_paths.get('readings'), file_paths.get('availability'))
                # A comparison uses the same source set, including the absence of readings in an old baseline.
                if not previous_id or previous['sources'].get('A10_01'):
                    file_set['A10_01'] = inputs.bundled_readings(file_set, PARTS, COMMON)
                if training:
                    file_set[TRAINING_SOURCE] = TRAINING
                destination = output / run_id
                run(file_set, destination, output / previous_id if previous_id else None, llm_client=client)
                return destination
            except Exception:
                for path, _ in files.values():
                    path.unlink(missing_ok=True)
                incoming.rmdir()
                raise

    class Server(ThreadingHTTPServer):
        next_archive_check = 0

        def get_request(self):
            client, address = super().get_request()
            client.settimeout(CLIENT_TIMEOUT_S)
            return client, address

        def service_actions(self):
            now = monotonic()
            if now >= self.next_archive_check:
                self.next_archive_check = now + 60
                try:
                    workspace_archive.purge_expired()
                except (ValueError, OSError):
                    logging.exception('Не удалось очистить архив маршрутов')

    with Server((host, port), RequestHandler) as server:
        url = f'http://127.0.0.1:{server.server_port}'
        print(f'Маршрут под замену · {url}', flush=True)
        if open_browser:
            Thread(target=open_new_tab, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
