"""Read an A02/A03 worksheet as a bounded table of literal cell values."""

import re
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError


MAX_ARCHIVE_BYTES = 12 * 1024 * 1024
MAX_TOTAL_BYTES = 32 * 1024 * 1024
MAX_XML_BYTES = 8 * 1024 * 1024
MAX_MEMBERS = 256
MAX_ROWS = 5_001
MAX_COLUMNS = 64
MAX_CELL_CHARS = 4_096
MAX_SHARED_STRINGS = MAX_ROWS * MAX_COLUMNS
SS_NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
STRICT_SS_NS = 'http://purl.oclc.org/ooxml/spreadsheetml/main'
REL_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
STRICT_REL_NS = 'http://purl.oclc.org/ooxml/officeDocument/relationships'
PACKAGE_REL_NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
CELL_REF = re.compile(r'([A-Z]{1,3})([1-9][0-9]{0,6})')
ROW_REF = re.compile(r'[1-9][0-9]{0,6}')


def rows(path):
    """Return the first visible worksheet. Empty positions use the empty string."""
    path = Path(path)
    try:
        if path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise ValueError('размер XLSX превышает 12 МиБ')
        with ZipFile(path) as archive:
            _check_package(archive)
            return _read_table(archive)
    except (BadZipFile, EOFError, KeyError, NotImplementedError, OSError, RuntimeError, ZlibError) as error:
        raise ValueError(f'{path.name}: не удалось прочитать книгу XLSX') from error
    except ValueError as error:
        raise ValueError(f'{path.name}: {error}') from error


def _check_package(archive):
    entries = archive.infolist()
    names = {entry.filename for entry in entries}
    if len(names) != len(entries):
        raise ValueError('в XLSX повторяются части книги')
    if len(names) > MAX_MEMBERS or sum(entry.file_size for entry in entries) > MAX_TOTAL_BYTES:
        raise ValueError('распакованная книга превышает допустимый размер')
    if any('vbaproject' in name.casefold() or 'macrosheets/' in name.casefold() for name in names):
        raise ValueError('сохраните книгу как XLSX без макросов')


def _xml(archive, name):
    entry = archive.getinfo(name)
    if entry.file_size > MAX_XML_BYTES:
        raise ValueError('часть XLSX превышает 8 МиБ')
    with archive.open(entry) as source:
        raw = source.read(MAX_XML_BYTES + 1)
    if len(raw) > MAX_XML_BYTES:
        raise ValueError('часть XLSX превышает 8 МиБ')
    try:
        if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
            content = raw.decode('utf-16')
        else:
            content = raw.decode('utf-8-sig')
        if '\x00' in content or '<!DOCTYPE' in content.upper():
            raise ValueError('недопустимый заголовок XML в XLSX')
        return ET.fromstring(content)
    except (UnicodeError, ET.ParseError) as error:
        raise ValueError('не удалось прочитать XML внутри XLSX') from error


def _target(relation):
    if relation.get('TargetMode', 'Internal') != 'Internal':
        raise ValueError('лист должен храниться внутри книги XLSX')
    target = relation.get('Target', '')
    part = PurePosixPath(target.removeprefix('/'))
    if not target or any(ch in target for ch in '\\:#?') or '..' in part.parts or part.suffix.lower() != '.xml':
        raise ValueError('некорректная ссылка на часть XLSX')
    return str(part if target.startswith('/') else PurePosixPath('xl') / part)


def _namespace(root, name):
    for uri in (SS_NS, STRICT_SS_NS):
        namespace = f'{{{uri}}}'
        if root.tag == namespace + name:
            return namespace
    raise ValueError(f'неподдерживаемая структура XLSX ({name})')


def _read_table(archive):
    workbook = _xml(archive, 'xl/workbook.xml')
    namespace = _namespace(workbook, 'workbook')
    xml = _xml(archive, 'xl/_rels/workbook.xml.rels')
    links = xml.findall(f'{{{PACKAGE_REL_NS}}}Relationship')
    relations = {link.get('Id'): link for link in links}
    if None in relations or len(relations) != len(links):
        raise ValueError('некорректные ссылки в книге XLSX')
    worksheets = {f'{base}/worksheet' for base in (REL_NS, STRICT_REL_NS)}
    shared = {f'{base}/sharedStrings' for base in (REL_NS, STRICT_REL_NS)}

    for sheet in workbook.findall(f'{namespace}sheets/{namespace}sheet'):
        if sheet.get('state', 'visible') != 'visible':
            continue
        relation_id = next((sheet.get(f'{{{uri}}}id') for uri in (REL_NS, STRICT_REL_NS)
                            if f'{{{uri}}}id' in sheet.attrib), None)
        relation = relations.get(relation_id)
        if relation is None:
            raise ValueError('в книге XLSX отсутствует ссылка на видимый лист')
        if relation.get('Type') in worksheets:
            break
    else:
        raise ValueError('в книге XLSX нет видимых листов с таблицей')

    shared_relations = [link for link in links if link.get('Type') in shared]
    if len(shared_relations) > 1:
        raise ValueError('книга XLSX содержит несколько таблиц общих строк')
    strings = _shared_strings(archive, shared_relations[0]) if shared_relations else []
    return _sheet_rows(_xml(archive, _target(relation)), strings)


def _text(cell, namespace):
    plain = cell.find(namespace + 't')
    if plain is not None:
        return plain.text or ''
    return ''.join(line.text or '' for line in cell.findall(f'{namespace}r/{namespace}t'))


def _shared_strings(archive, relation):
    root = _xml(archive, _target(relation))
    namespace = _namespace(root, 'sst')
    items = root.findall(namespace + 'si')
    if len(items) > MAX_SHARED_STRINGS:
        raise ValueError('слишком много текстовых ячеек в книге XLSX')
    return [_text(item, namespace) for item in items]


def _cell_value(cell, namespace, strings, reference):
    if cell.find(namespace + 'f') is not None:
        raise ValueError(f'в ячейке {reference} есть формула. Сохраните вычисленное значение как данные')
    kind = cell.get('t', 'n')
    value = cell.findtext(namespace + 'v', '')
    if kind == 's':
        if not re.fullmatch(r'[0-9]{1,6}', value) or int(value) >= len(strings):
            raise ValueError(f'в ячейке {reference} неверная ссылка на текст')
        value = strings[int(value)]
    elif kind == 'inlineStr':
        inline = cell.find(namespace + 'is')
        value = _text(inline, namespace) if inline is not None else ''
    elif kind not in {'n', 'str', 'd', 'b'}:
        raise ValueError(f'в ячейке {reference} ошибка или неподдерживаемый тип данных')
    if len(value) > MAX_CELL_CHARS:
        raise ValueError(f'ячейка {reference} длиннее {MAX_CELL_CHARS} символов')
    return value


def _sheet_rows(root, strings):
    namespace = _namespace(root, 'worksheet')
    result = []
    width = 0
    for line in root.findall(f'{namespace}sheetData/{namespace}row'):
        cells = line.findall(namespace + 'c')
        number = line.get('r')
        if number is None:
            first_ref = CELL_REF.fullmatch(cells[0].get('r', '')) if cells else None
            number = first_ref[2] if first_ref else str(len(result) + 1)
        if not ROW_REF.fullmatch(number) or not len(result) < int(number) <= MAX_ROWS:
            raise ValueError(f'строки XLSX должны идти по порядку, максимум {MAX_ROWS}')
        result.extend([] for _ in range(int(number) - len(result) - 1))
        current = []
        for cell in cells:
            reference = cell.get('r')
            column = len(current) + 1
            if reference is not None:
                match = CELL_REF.fullmatch(reference)
                if match is None or match[2] != number:
                    raise ValueError(f'неправильные координаты ячейки {reference}')
                column = 0
                for letter in match[1]:
                    column = 26 * column + ord(letter) - ord('A') + 1
            if not len(current) < column <= MAX_COLUMNS:
                raise ValueError(f'столбцы XLSX должны идти по порядку, максимум {MAX_COLUMNS}')
            current.extend([''] * (column - len(current) - 1))
            current.append(_cell_value(cell, namespace, strings, reference or f'{number}/{column}'))
        width = max(width, len(current))
        result.append(current)
    if not width or not any(any(line) for line in result):
        raise ValueError('первый видимый лист XLSX пуст')
    for line in result:
        line.extend([''] * (width - len(line)))
    return result
