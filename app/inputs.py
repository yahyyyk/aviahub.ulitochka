"""Read the distributed A02–A10 files and preserve their provenance."""

import csv
import hashlib
import re
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
FIELDS = {
    'A02': 'requirement_id part_id element_id feature_type locator x_mm y_mm z_mm parameter nominal_or_limit lower_deviation upper_deviation unit reference_bases measurement_id note',
    'A05_01': 'machine_id model equipment_type cnc_type available operation_ids capacity_x_mm capacity_y_mm capacity_z_mm tool_slots max_spindle_rpm max_feed_mm_min positioning_limit_mm constraints',
    'A05_02': 'operation_id operation_name method machine_ids transition_ids control measurement_ids setup_min_per_batch piece_min note',
    'A05_03': 'transition_id operation_id action tool_id fixture_ids cutting_resource_id',
    'A06_01': 'resource_id category description diameter_mm work_length_mm machine_ids note',
    'A06_02': 'cutting_resource_id material tool_id machine_ids n_min_rpm n_max_rpm feed_min_mm_min feed_max_mm_min ap_min_mm ap_max_mm note',
    'A10_03': 'machine_id available scenario note',
}
CATALOG = {'machines': 'A05_01', 'operations': 'A05_02', 'transitions': 'A05_03',
           'resources': 'A06_01', 'modes': 'A06_02'}
ASSIGNMENT_FIELDS = ('Деталь', 'Материал', 'Заготовка', 'Габариты детали', 'Партия', 'Момент прогноза')


def choose(parent, pattern, optional=False):
    patterns = (pattern,) if isinstance(pattern, str) else pattern
    files = sorted({path for mask in patterns for path in parent.rglob(mask)})
    if optional and not files:
        return None
    if len(files) != 1:
        raise ValueError(f'{parent}: ожидается один файл {" или ".join(patterns)}, найдено {len(files)}')
    return files[0]


def csv_rows(path, kind):
    if kind == 'A02' and path.suffix.casefold() == '.xlsx':
        headers, *cells = worksheet(path)
        if not all(headers) or len(headers) != len(set(headers)):
            raise ValueError(f'{path.name}: заголовки таблицы должны быть непустыми и уникальными')
        rows = [dict(zip(headers, row)) for row in cells]
    else:
        with path.open(encoding='utf-8-sig', newline='') as source:
            reader = csv.DictReader(source)
            headers = reader.fieldnames or []
            rows = list(reader)
    missing = set(FIELDS[kind].split()) - set(headers)
    if missing:
        raise ValueError(f'{path.name}: отсутствуют столбцы {", ".join(sorted(missing))}')
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError(f'{path.name}: число полей в строке отличается от заголовка')
    if not rows:
        raise ValueError(f'{path.name}: таблица без строк')
    return [{key: value.strip() for key, value in row.items()} for row in rows]


def worksheet(path):
    from xlsx_inputs import rows

    table = [[cell.strip() for cell in row] for row in rows(path)]
    populated = [row for row in table if any(row)]
    if not populated:
        raise ValueError(f'{path.name}: таблица без значений')
    width = max(index for row in populated for index, cell in enumerate(row, start=1) if cell)
    return [row[:width] for row in populated]


def word(path):
    limit = 4_000_000
    try:
        with ZipFile(path) as archive:
            parts = [entry for entry in archive.infolist() if entry.filename == 'word/document.xml']
            if len(parts) != 1:
                raise ValueError(f'{path.name}: ожидается один XML основного документа Word')
            entry = parts[0]
            if entry.file_size > limit:
                raise ValueError(f'{path.name}: слишком большой XML документа')
            with archive.open(entry) as stream:
                raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise ValueError(f'{path.name}: слишком большой XML документа')
        if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
            xml = raw.decode('utf-16')
        elif raw.startswith(b'<\0'):
            xml = raw.decode('utf-16-le')
        elif raw.startswith(b'\0<'):
            xml = raw.decode('utf-16-be')
        else:
            xml = raw.decode('utf-8-sig')
        if '\0' in xml or '<!DOCTYPE' in xml.upper():
            raise ValueError(f'{path.name}: недопустимый заголовок XML в DOCX')
        return ET.fromstring(xml)
    except (BadZipFile, EOFError, OSError, RuntimeError, NotImplementedError, ZlibError,
            UnicodeError, ET.ParseError) as error:
        raise ValueError(f'{path.name}: не удалось прочитать XML документа') from error


def paragraph_text(node):
    return ''.join(t.text or '' for t in node.iter(W + 't')).strip()


def dimensions(value):
    match = re.search(r'(\d+(?:[.,]\d+)?)\s*[×xх]\s*(\d+(?:[.,]\d+)?)\s*[×xх]\s*(\d+(?:[.,]\d+)?)\s*мм', value, re.I)
    if not match:
        raise ValueError(f'В A03 нужны три размера в мм, получено «{value}»')
    return [float(v.replace(',', '.')) for v in match.groups()]


def assignment(path):
    if path.suffix.casefold() == '.xlsx':
        fields = {}
        for row in worksheet(path):
            if len(row) >= 2 and row[0] in ASSIGNMENT_FIELDS:
                if row[0] in fields:
                    raise ValueError(f'{path.name}: повторяется поле A03 «{row[0]}»')
                fields[row[0]] = row[1]
        return assignment_values(fields, path.name)
    document = word(path)
    values = {}
    for row in document.iter(W + 'tr'):
        cells = [paragraph_text(cell) for cell in row.findall(W + 'tc')]
        if len(cells) == 2:
            values[cells[0]] = cells[1]
    return assignment_values(values, path.name)


def assignment_values(values, filename):
    missing = [key for key in ASSIGNMENT_FIELDS if not values.get(key)]
    if missing:
        raise ValueError(f'{filename}: дополните A03, отсутствуют поля {", ".join(missing)}')
    date = re.search(r'(\d{2}\.\d{2}\.\d{4})\s+(\d{2}:\d{2})\s*мск', values['Момент прогноза'], re.I)
    batch = re.search(r'(\d+)\s*шт', values['Партия'])
    if not date or not batch or not int(batch[1]):
        raise ValueError('В A03 укажите дату ДД.ММ.ГГГГ ЧЧ:ММ мск и положительную партию в штуках')
    return {
        'part_id': values['Деталь'].split('·')[0].strip(), 'name': values['Деталь'],
        'material': values['Материал'], 'stock': values['Заготовка'],
        'stock_mm': dimensions(values['Заготовка']), 'finished_mm': dimensions(values['Габариты детали']),
        'batch': int(batch[1]), 'moment': datetime.strptime(f'{date[1]} {date[2]} +0300', '%d.%m.%Y %H:%M %z'),
        'fields': values,
    }


def norms(path, forms, forecast_form):
    consumers = {
        'N01': 'Документация', 'N02': 'Маршрут и МК', 'N03': 'Переходы и ОК',
        'N04': 'Переходы и ОК-ТК', 'N05': 'Карта эскизов', 'N06': 'Переходы и базирование',
        'N07': 'Прогноз', 'U01': 'Геометрия', 'U02': 'Геометрия и контроль',
        'U03': 'Маршрут и переходы', 'U04': 'Маршрут и карты', 'U05': 'Документация',
        'U06': 'Входные данные и прогноз', 'U07': 'Прогноз', 'U08': 'Разметка прогноза',
        'U09': 'Проверка прогноза', 'U10': 'Прогноз',
    }
    rows = []
    for paragraph in word(path).iter(W + 'p'):
        match = re.match(r'^([NU]\d{2})\.\s*(.*)', paragraph_text(paragraph))
        if match and match[1] in consumers:
            rows.append({'id': match[1], 'text': match[2], 'source': path.name, 'consumer': consumers[match[1]]})
    if set(consumers) != {row['id'] for row in rows}:
        raise ValueError(f'{path.name}: проверьте наличие пунктов N01–N07 и U01–U10')
    schema = {}
    for key, file, required in (
        ('cards', forms, ('№ оп.', 'Рабочее место', 'Оборудование ID', 'Содержание перехода', 'Результат / заключение')),
        ('forecast', forecast_form, ('Станок ID', 'Горизонт, ч', 'Возможные признаки риска', 'Влияние на рекомендацию')),
    ):
        fields = [paragraph_text(cell) for cell in word(file).iter(W + 'tc')]
        if any(field not in fields for field in required):
            raise ValueError(f'{file.name}: изменена структура формы A07')
        schema[key] = list(required)
    return {'rules': rows, 'forms': {'cards': forms.name, 'forecast': forecast_form.name, 'fields': schema},
            'used_by': ['geometry', 'forecast', 'route', 'transitions', 'documentation']}


def locate(part_dir, common, step=None, requirements=None, job=None, readings=None, availability=None):
    if part_dir:
        step = step or choose(part_dir, '*.[sS][tT][eE][pP]', True) or choose(part_dir, '*.[sS][tT][pP]')
        requirements = requirements or choose(part_dir, ('*_Требования.csv', '*_Требования.xlsx'))
        job = job or choose(part_dir, ('*_Задание.docx', '*_Задание.xlsx'))
        readings = readings or choose(part_dir, '*A10_01*.csv', True)
    if not all((step, requirements, job)):
        raise ValueError('Укажите папку детали или файлы STEP, A02 (CSV/XLSX) и A03 (DOCX/XLSX)')
    files = {'STEP': step, 'A02': requirements, 'A03': job, 'A10_01': readings, 'A10_03': availability}
    for code in ('A04', 'A07_01', 'A07_02'):
        files[code] = choose(common, f'*{code}*.docx')
    for code in (*CATALOG.values(), 'A08', 'A09'):
        files[code] = choose(common, f'*{code}*.csv')
    for path in (path for path in files.values() if path is not None):
        if not path.is_file():
            raise ValueError(f'Файл не найден: {path}')
    return files


def file_sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bundled_readings(files, parts, common):
    """Use a bundle's A10_01 only for the same three source files."""
    if files['A10_01'] is not None or not parts.is_dir():
        return files['A10_01']
    keys = ('STEP', 'A02', 'A03')
    submitted = tuple(file_sha256(files[key]) for key in keys)
    matches = []
    for folder in parts.iterdir():
        if not folder.is_dir():
            continue
        try:
            readings = choose(folder, '*A10_01*.csv', optional=True)
            if readings is not None:
                bundle = locate(folder, common, readings=readings)
                if submitted == tuple(file_sha256(bundle[key]) for key in keys):
                    matches.append(readings)
        except (OSError, ValueError):
            continue
    return matches[0] if len(matches) == 1 else None


def manifest(files, project):
    sources = {}
    for code, path in files.items():
        if path is None:
            continue
        resolved = path.resolve()
        shown = resolved.relative_to(project) if resolved.is_relative_to(project) else resolved
        sources[code] = {'path': str(shown), 'file': path.name,
                         'sha256': file_sha256(path)}
    return sources
