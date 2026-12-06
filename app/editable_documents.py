"""Editable Word cards from the same A07 report rows as the PDF export."""

from io import BytesIO
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from report_data import control_for_display, explain_risk_reason

WORD = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
RELS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PACKAGE_RELS = 'http://schemas.openxmlformats.org/package/2006/relationships'
CONTENT_TYPES = 'http://schemas.openxmlformats.org/package/2006/content-types'
XML_SPACE = '{http://www.w3.org/XML/1998/namespace}space'
ET.register_namespace('w', WORD)
ET.register_namespace('r', RELS)

PAGE_WIDTH = 16838
PAGE_HEIGHT = 11906
MARGIN = 710
TABLE_WIDTH = PAGE_WIDTH - MARGIN * 2
INK = '1C2A32'
BLUE = '22577A'
GRID = 'B6C8D1'
BAND = 'EDF4F6'
XML_CONTROLS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')


def node(parent, name, **values):
    tag = f'{{{WORD}}}{name}'
    attrs = {f'{{{WORD}}}{key}': str(value) for key, value in values.items()}
    return ET.SubElement(parent, tag, attrs) if parent is not None else ET.Element(tag, attrs)


def display(value, missing='Не указано'):
    return str(value) if value is not None and value != '' else missing


def add_run(parent, value):
    run = node(parent, 'r')
    clean = XML_CONTROLS.sub('', str(value))
    for index, line in enumerate(clean.splitlines() or ['']):
        if index:
            node(run, 'br')
        text = node(run, 't')
        text.set(XML_SPACE, 'preserve')
        text.text = line
    return run


def paragraph(parent, value, style='Normal', *, keep_next=False):
    block = node(parent, 'p')
    props = node(block, 'pPr')
    node(props, 'pStyle', val=style)
    if keep_next:
        node(props, 'keepNext')
    add_run(block, value)
    return block


def table(parent, headers, rows, widths, *, numeric=()):
    # Explicit, fixed columns remain legible on subsequent pages in Word and LibreOffice.
    fitted = [round(TABLE_WIDTH * weight / sum(widths)) for weight in widths[:-1]]
    fitted.append(TABLE_WIDTH - sum(fitted))
    grid = node(parent, 'tbl')
    props = node(grid, 'tblPr')
    node(props, 'tblW', w=TABLE_WIDTH, type='dxa')
    borders = node(props, 'tblBorders')
    for edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        node(borders, edge, val='single', sz=4, color=GRID)
    node(props, 'tblLayout', type='fixed')
    margin = node(props, 'tblCellMar')
    for edge, size in (('top', 60), ('left', 90), ('bottom', 60), ('right', 90)):
        node(margin, edge, w=size, type='dxa')
    columns = node(grid, 'tblGrid')
    for width in fitted:
        node(columns, 'gridCol', w=width)
    for index, values in enumerate((headers, *rows)):
        row = node(grid, 'tr')
        row_props = node(row, 'trPr')
        node(row_props, 'cantSplit')
        if not index:
            node(row_props, 'tblHeader')
        for column, (value, width) in enumerate(zip(values, fitted)):
            cell = node(row, 'tc')
            cell_props = node(cell, 'tcPr')
            node(cell_props, 'tcW', w=width, type='dxa')
            if not index:
                node(cell_props, 'shd', val='clear', fill=BAND)
            node(cell_props, 'vAlign', val='top')
            block = paragraph(cell, display(value), 'CardHeader' if not index else 'CardCell', keep_next=not index)
            if column in numeric:
                node(block.find(f'{{{WORD}}}pPr'), 'jc', val='right')


def styles():
    root = node(None, 'styles')
    for ident, label, size, before, after in (
            ('Normal', 'Normal', 20, 0, 100), ('Title', 'Title', 38, 0, 160),
            ('Heading1', 'heading 1', 30, 200, 125), ('Heading2', 'heading 2', 23, 125, 65),
            ('CardCell', 'Ячейка технологической карты', 18, 0, 0),
            ('CardHeader', 'Заголовок технологической карты', 18, 0, 0), ('Footer', 'Footer', 16, 0, 0)):
        style = node(root, 'style', type='paragraph', styleId=ident, **({'default': '1'} if ident == 'Normal' else {}))
        node(style, 'name', val=label)
        if ident != 'Normal':
            node(style, 'basedOn', val='Normal')
        if ident in {'Title', 'Heading1', 'Heading2'}:
            node(style, 'qFormat')
        properties = node(style, 'pPr')
        if ident in {'Title', 'Heading1', 'Heading2'}:
            node(properties, 'keepNext')
            node(properties, 'keepLines')
        if ident == 'Footer':
            node(node(properties, 'tabs'), 'tab', val='right', pos=TABLE_WIDTH)
        node(properties, 'spacing', before=before, after=after, line=240 if ident.startswith('Card') else 258, lineRule='auto')
        if ident in {'Heading1', 'Heading2'}:
            node(properties, 'outlineLvl', val=int(ident[-1]) - 1)
        run = node(style, 'rPr')
        node(run, 'rFonts', ascii='Arial', hAnsi='Arial', cs='Arial', eastAsia='Arial')
        if ident in {'Title', 'Heading1', 'Heading2', 'CardHeader'}:
            node(run, 'b')
        node(run, 'color', val=BLUE if ident in {'Heading1', 'Heading2', 'CardHeader'} else INK)
        node(run, 'sz', val=size)
        node(run, 'szCs', val=size)
        node(run, 'lang', val='ru-RU')
    return root


def operation_status(operation):
    return f"{operation.get('control_status_text', operation['status_text'])}. {explain_risk_reason(operation['reason'])}"


def route_card(body, result, cards, control):
    job = result['job']
    paragraph(body, f"Маршрутная карта (МК) / {job['part_id']}", 'Title')
    paragraph(body, '\n'.join((display(job['name']), f"Материал — {display(job['material'])}",
                              f"Заготовка — {display(job['stock'])}", f"Партия — {display(job['batch'])} шт.")))
    if result.get('workshop'):
        paragraph(body, result['workshop'])
    if result.get('stop'):
        paragraph(body, result['stop'])
    paragraph(body, 'Заготовка и партия заданы в A03. Время подготовки на партию (Тпз) и время на деталь (Тшт) взяты из A05_02. Норма расхода материала в комплекте отсутствует.')
    if form := result.get('norms', {}).get('forms', {}).get('cards'):
        paragraph(body, f'Форма {form}. Критерии годности приведены по требованиям A02.')
    rows = [(op['number'], f"{op['name']} ({op['code']})", op['workplace'],
             display(op['machine'], 'Не назначено'), op['setup_min'], op['piece_min'], op['card'],
             operation_status(control if op['code'] == 'OP80' and control else op)) for op in cards]
    if rows:
        table(body, ('№ оп.', 'Операция и код A05', 'Рабочее место', 'ID места', 'Тпз, мин',
                     'Тшт, мин', 'Карта', 'Статус и основание'), rows, (38, 115, 92, 63, 48, 48, 55, 282),
              numeric=(0, 4, 5))
    else:
        paragraph(body, 'Операции отсутствуют в расчёте.')


def operation_cards(body, cards):
    paragraph(body, 'Операционные карты (ОК)', 'Heading1')
    operations = [op for op in cards if op['code'] != 'OP80']
    if not operations:
        paragraph(body, 'Операции обработки отсутствуют в расчёте.')
    for op in operations:
        paragraph(body, f"{op['card']} / {op['name']}", 'Heading2', keep_next=True)
        paragraph(body, f"Операция {op['number']} / {op['code']}. Рабочее место — {op['workplace']}. Оборудование — {display(op['machine'], 'не назначено')}.", keep_next=True)
        paragraph(body, operation_status(op), keep_next=True)
        if op['setup']:
            paragraph(body, op['setup'], keep_next=True)
        if op.get('sketch'):
            paragraph(body, f"Связанная карта эскизов — {op['sketch']}.", keep_next=True)
        if op['transitions']:
            rows = [(row['code'], row['action'], row['tooling'], row['mode'], row['control']) for row in op['transitions']]
            table(body, ('Переход и код A05', 'Содержание перехода', 'Оснастка и инструмент',
                         'Режимы n / F / ap', 'Требование и контроль'), rows, (78, 195, 137, 161, 206))
        else:
            paragraph(body, 'Переходы не назначены в текущем расчёте.')


def control_card(body, control):
    paragraph(body, 'Операционная карта технического контроля (ОК-ТК)', 'Heading1')
    if not control:
        paragraph(body, 'Операция технического контроля отсутствует в расчёте.')
        return
    paragraph(body, f"{control['card']} / {control['name']}", 'Heading2')
    paragraph(body, f"Рабочее место — {control['workplace']}. Оборудование — {display(control['machine'], 'не назначено')}.", keep_next=True)
    paragraph(body, operation_status(control), keep_next=True)
    if control['transitions']:
        codes = ', '.join(row['code'] for row in control['transitions'])
        paragraph(body, f'Переходы контроля — {codes}.', keep_next=True)
    rows = [(f'{index:02d}', row['id'], f"{row['element']} / {row['parameter']}", row['criterion'], row['method'],
             'Подлежит измерению') for index, row in enumerate(control['controls'], 1)]
    if rows:
        table(body, ('№ пер.', 'A02', 'Элемент и параметр', 'Критерий годности', 'Метод и средство',
                     'Результат / заключение'), rows, (48, 52, 148, 169, 205, 115), numeric=(0,))
    else:
        paragraph(body, 'Строки технического контроля отсутствуют в расчёте. Требования и средства измерений уточняет технолог.')


def document(result):
    root = node(None, 'document')
    body = node(root, 'body')
    cards = result['cards']
    control = control_for_display(cards)
    route_card(body, result, cards, control)
    operation_cards(body, cards)
    control_card(body, control)
    if questions := result.get('questions'):
        paragraph(body, 'Вопросы технологу', 'Heading2')
        for question in questions:
            paragraph(body, explain_risk_reason(question))
    section = node(body, 'sectPr')
    footer = node(section, 'footerReference', type='default')
    footer.set(f'{{{RELS}}}id', 'rId2')
    node(section, 'pgSz', w=PAGE_WIDTH, h=PAGE_HEIGHT, orient='landscape')
    node(section, 'pgMar', top=MARGIN, right=MARGIN, bottom=MARGIN, left=MARGIN, header=330, footer=330, gutter=0)
    return root


def footer():
    root = node(None, 'ftr')
    line = paragraph(root, 'Маршрут под замену / На рассмотрение технологу', 'Footer')
    node(node(line, 'r'), 'tab')
    page_number = node(line, 'fldSimple', instr='PAGE')
    add_run(page_number, '1')
    return root


def render(result):
    """Return a DOCX containing editable cards, using only the Python standard library."""
    types = ET.Element('Types', xmlns=CONTENT_TYPES)
    for extension, content in (('rels', 'application/vnd.openxmlformats-package.relationships+xml'), ('xml', 'application/xml')):
        ET.SubElement(types, 'Default', Extension=extension, ContentType=content)
    for name, kind in (('document.xml', 'document.main'), ('styles.xml', 'styles'), ('footer1.xml', 'footer')):
        ET.SubElement(types, 'Override', PartName=f'/word/{name}',
                      ContentType=f'application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}+xml')
    package = ET.Element('Relationships', xmlns=PACKAGE_RELS)
    ET.SubElement(package, 'Relationship', Id='rId1', Type=f'{RELS}/officeDocument', Target='word/document.xml')
    word_links = ET.Element('Relationships', xmlns=PACKAGE_RELS)
    ET.SubElement(word_links, 'Relationship', Id='rId1', Type=f'{RELS}/styles', Target='styles.xml')
    ET.SubElement(word_links, 'Relationship', Id='rId2', Type=f'{RELS}/footer', Target='footer1.xml')
    parts = {'[Content_Types].xml': types, '_rels/.rels': package, 'word/document.xml': document(result),
             'word/_rels/document.xml.rels': word_links, 'word/styles.xml': styles(), 'word/footer1.xml': footer()}
    output = BytesIO()
    with ZipFile(output, 'w', compression=ZIP_DEFLATED) as archive:
        for name, element in parts.items():
            archive.writestr(name, ET.tostring(element, encoding='utf-8', xml_declaration=True))
    return output.getvalue()


def write(path, result):
    content = render(result)
    if hasattr(path, 'write'):
        path.write(content)
    else:
        Path(path).write_bytes(content)
