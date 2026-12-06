"""A07 cards and forecast summary in PDF, with operation-number links."""

import os
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import CondPageBreak, KeepTogether, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, TableStyle

INK = colors.HexColor('#1c2a32')
BLUE = colors.HexColor('#22577a')
GRID = colors.HexColor('#b6c8d1')
BAND = colors.HexColor('#edf4f6')
FONT = 'MVP-Sans'
BOLD = 'MVP-Sans-Bold'


def register_font():
    if FONT in pdfmetrics.getRegisteredFontNames():
        return
    font = os.environ.get('MVP_PDF_FONT')
    options = [(font, font)] if font else []
    assets = Path(__file__).resolve().parent.parent / 'assets/fonts'
    options.append((assets / 'DejaVuSans.ttf', assets / 'DejaVuSans-Bold.ttf'))
    options += [
        ('/System/Library/Fonts/Supplemental/Arial.ttf', '/System/Library/Fonts/Supplemental/Arial Bold.ttf'),
        ('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
    ]
    for normal, bold in options:
        if Path(normal).is_file() and Path(bold).is_file():
            pdfmetrics.registerFont(TTFont(FONT, normal))
            pdfmetrics.registerFont(TTFont(BOLD, bold))
            pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=BOLD)
            return
    raise ValueError('Для PDF укажите MVP_PDF_FONT, путь к TTF со знаками кириллицы')


def style(name, size, leading, font=FONT, color=INK):
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=leading, textColor=color,
                          alignment=TA_LEFT, splitLongWords=True, spaceAfter=0)


def p(value, kind='body', markup=False):
    looks = {'title': (19, 24, BOLD, INK), 'section': (12, 16, BOLD, BLUE),
             'body': (9.5, 13, FONT, INK), 'cell': (8.3, 11, FONT, INK),
             'head': (8.3, 11, BOLD, INK)}
    content = str(value) if markup else escape(str(value if value not in (None, '') else '—')).replace('\n', '<br/>')
    return Paragraph(content, style(kind, *looks[kind]))


def table(headers, rows, widths):
    content = [[p(label, 'head') for label in headers]]
    content.extend([[value if isinstance(value, Paragraph) else p(value, 'cell') for value in row] for row in rows])
    result = LongTable(content, colWidths=widths, repeatRows=1, hAlign='LEFT', splitByRow=True)
    result.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), BAND),
        ('LINEBELOW', (0, 0), (-1, 0), 0.8, BLUE),
        ('LINEBELOW', (0, 1), (-1, -1), 0.35, GRID),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))
    return result


def build_pdf(path, story, part, section, workshop=None):
    target = path if hasattr(path, 'write') else str(path)
    doc = SimpleDocTemplate(target, pagesize=landscape(A4), leftMargin=33, rightMargin=33,
                            topMargin=36, bottomMargin=34, title=f'{part} | {section}', author='Маршрут под замену')

    def footer(canvas, doc):
        canvas.saveState()
        _, height = doc.pagesize
        canvas.setStrokeColor(GRID)
        canvas.line(doc.leftMargin, height - 27, doc.pagesize[0] - doc.rightMargin, height - 27)
        canvas.setFont(FONT, 8)
        canvas.setFillColor(INK)
        canvas.drawString(doc.leftMargin, height - 20, f'{part}  /  {section}')
        canvas.drawString(doc.leftMargin, 17, workshop or 'Учебный технологический процесс · на рассмотрение технологу')
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 17, str(doc.page))
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)


def section(story, title, caption='', anchor=None):
    story.append(CondPageBreak(91))
    heading = p(f'<a name="{anchor}"/>{escape(title)}', 'section', True) if anchor else p(title, 'section')
    heading.keepWithNext = True
    story.extend([Spacer(1, 8), heading])
    if caption:
        description = p(caption)
        description.keepWithNext = True
        story.append(description)
    story.append(Spacer(1, 5))


def control_table(controls):
    return table(['№ пер.', 'A02', 'Элемент и параметр', 'Критерий годности', 'Метод и средство',
                  'Результат / заключение'], [
        [f'{number:02d}', row['id'], f"{row['element']} · {row['parameter']}", row['criterion'], row['method'], 'Подлежит измерению']
        for number, row in enumerate(controls, start=1)
    ], [57, 57, 164, 186, 179, 120])


def cards_pdf(path, result):
    register_font()
    job = result['job']
    cards = result['cards']
    part = job['part_id']
    story = [p('Маршрутная карта · МК', 'title'), Spacer(1, 5),
             p(f"{job['name']}  ·  {job['material']}  ·  {job['stock']}  ·  Партия {job['batch']} шт."),
             p('A03 задаёт заготовку и партию. Нормы времени взяты из A05_02. Норма расхода материала в комплекте отсутствует.'),
             Spacer(1, 6)]
    story.append(table(['№ оп.', 'Операция / A05', 'Рабочее место', 'Оборудование\nID', 'Тпз, мин', 'Тшт, мин', 'Карта', 'Статус и основание'], [
        [op['number'], f"{op['name']} ({op['code']})", op['workplace'], op['machine'] or '—',
         op['setup_min'], op['piece_min'], p(f'<link href="#op-{op["number"]}" color="#22577a">{escape(op["card"])}</link>', 'cell', True),
         f"{op.get('control_status_text', op['status_text'])}. {op['reason']}"] for op in cards
    ], [41, 135, 85, 88, 45, 44, 66, 259]))
    for op in cards:
        block = []
        section(block, f"{op['card']} · {op['name']}",
                f"Операция {op['number']} / {op['code']}  ·  {op['workplace']}  ·  {op['machine'] or 'Станок не назначен'}", f'op-{op["number"]}')
        block.append(p(f"{op.get('control_status_text', op['status_text'])}. {op['reason']}"))
        if op['setup']:
            block.append(p(op['setup']))
        if op.get('sketch'):
            label = escape(op['sketch'])
            block.append(p(f'<link href="#sketch" color="#22577a">Связанная КЭ {label}</link>', markup=True))
        if op['transitions']:
            block.extend([Spacer(1, 5), table(['Переход / A05', 'Содержание перехода', 'Оснастка и инструмент',
                                              'Режимы n / F / ap', 'Требование и контроль'], [
                [row['code'], row['action'], row['tooling'], row['mode'], row['control']]
                for row in op['transitions']
            ], [69, 193, 148, 157, 196])])
        story.append(KeepTogether(block[1:]))
        if op['controls']:
            story.extend([Spacer(1, 5), control_table(op['controls'])])
    if result.get('sketch_data'):
        story.extend([PageBreak(), p('<a name="sketch"/>', markup=True), *sketch_story(result)])
    story.append(Spacer(1, 8))
    story.append(p(f"Форма {result['norms']['forms']['cards']}. Правила N01–N06 и U01–U05 в отчёте роли «Нормативы»."))
    story.append(p('Сводка прогноза по A07_02 и вопросы технологу прилагаются к комплекту.'))
    build_pdf(path, story, part, 'МК и операционные карты', result.get('workshop'))


def control_pdf(path, result):
    from report_data import control_for_display

    register_font()
    job = result['job']
    story = [p('Карта технического контроля · ОК-ТК', 'title'), Spacer(1, 5),
             p(f"{job['name']}  ·  {job['material']}  ·  Партия {job['batch']} шт.")]
    op = control_for_display(result['cards'])
    if op and op['controls']:
        station = f"{op['machine']} · {op['workplace']}" if op['machine'] else op['workplace']
        section(story, f"{op['card']} · {op['name']}",
                f"Операция {op['number']} / {op['code']}  ·  {station}  ·  {len(op['controls'])} проверок")
        story.append(p(f"{op['control_status_text']}. {op['reason']}"))
        if op['transitions']:
            story.append(p('Переходы: ' + ', '.join(row['code'] for row in op['transitions']) + '.'))
        story.extend([Spacer(1, 5), control_table(op['controls'])])
    story.extend([Spacer(1, 8), p(f"Форма {result['norms']['forms']['cards']}. Критерии годности по требованиям A02.")])
    build_pdf(path, story, job['part_id'], 'Карта технического контроля', result.get('workshop'))


def forecast_pdf(path, result):
    register_font()
    forecast = result['forecast_view']
    story = [p('Сводка прогноза отказов', 'title'), Spacer(1, 5),
             p(f"{forecast['model']}  ·  Расчёт {forecast['moment']}"), Spacer(1, 6),
             table(['Станок', 'Горизонт, ч', 'Риск', 'Признаки риска и время наблюдения', 'Влияние на маршрут'],
                   [[row['machine'], '24', row['risk_text'], row['evidence'], row['influence']]
                    for row in forecast['rows']], [64, 75, 96, 266, 262])]
    section(story, 'Временная проверка на синтетической истории')
    if forecast['metrics']:
        story.append(table(['Показатель', 'Модель', 'Базовый прогноз'], forecast['metrics'], [315, 224, 224]))
        story.append(Spacer(1, 5))
    for line in forecast['notes']:
        story.append(p(line))
        story.append(Spacer(1, 4))
    story.append(p(f"Форма {result['norms']['forms']['forecast']}. Разметка и проверка по A04 U08–U10."))
    build_pdf(path, story, result['job']['part_id'], 'Сводка A07_02', result.get('workshop'))


def sketch_story(result):
    from reportlab.graphics.shapes import Circle, Drawing, Line, Rect, String

    data = result['sketch_data']
    op = next(op for op in result['cards'] if op.get('sketch'))
    target = data['target']
    west, south, east, north = data['rectangle']
    scale = min(390 / (east - west), 295 / (north - south))
    drawing = Drawing(762, 349)
    x = lambda value: 42 + (value - west) * scale
    y = lambda value: 31 + (value - south) * scale
    width, height = (east - west) * scale, (north - south) * scale
    drawing.add(Rect(x(west), y(south), width, height, fillColor=BAND, strokeColor=INK, strokeWidth=1.3))
    for xmin, ymin, xmax, ymax, radius in data['pockets']:
        drawing.add(Rect(x(xmin), y(ymin), (xmax - xmin) * scale, (ymax - ymin) * scale,
                         rx=radius * scale, ry=radius * scale, fillColor=colors.white, strokeColor=INK))
    for line_x in data['step_lines']:
        drawing.add(Line(x(line_x), y(south), x(line_x), y(north), strokeColor=INK))
    for hole in data['holes']:
        highlight = hole['id'] == target['id']
        drawing.add(Circle(x(hole['x']), y(hole['y']), hole['diameter'] * scale / 2,
                           fillColor=colors.HexColor('#dce9f5') if highlight else colors.white,
                           strokeColor=BLUE if highlight else INK, strokeWidth=2.4 if highlight else 1))
    cx, cy = x(target['x']), y(target['y'])
    reach = target['diameter'] * scale / 2 + 9
    for a, b, c, d in [(cx - reach, cy, cx + reach, cy), (cx, cy - reach, cx, cy + reach)]:
        drawing.add(Line(a, b, c, d, strokeColor=BLUE, strokeDashArray=[4, 3]))
    drawing.add(Line(cx + reach - 5, cy, 475, cy + 14, strokeColor=BLUE, strokeWidth=1.2))
    drawing.add(String(490, cy + 11, f"{target['id']}  ·  цилиндрическая стенка", fontName=BOLD, fontSize=11, fillColor=BLUE))
    for index, line in enumerate(data['dimensions']):
        drawing.add(String(490, cy - 10 - 16 * index, line, fontName=FONT, fontSize=9.6, fillColor=INK))
    drawing.add(String(x(west), 12, 'B · X = 0', fontName=FONT, fontSize=10, fillColor=INK))
    drawing.add(String(x(east) - 53, 12, 'C · Y = 0', fontName=FONT, fontSize=10, fillColor=INK))
    return [p(f"Карта эскизов · {op['sketch']}", 'title', markup=False),
            p(f"{result['job']['part_id']} · операция {op['number']} / {op['code']} · переход {data['transition']}"),
            p('Вид сверху, проекция XY по STEP. Масштаб схематический. Допуски и базы нанесены по A02.'),
            drawing, p(f"Установ и закрепление: {op['setup']}"),
            p(f"Связанные карты: {op['card']} и ОК-ТК. Исходная геометрия: {result['sources']['STEP']['file']}." )]


def sketch_pdf(path, result):
    register_font()
    build_pdf(path, sketch_story(result), result['job']['part_id'], 'Карта эскизов', result.get('workshop'))
