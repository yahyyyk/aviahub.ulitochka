import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import xlsx_inputs


class WorkbookInputTests(unittest.TestCase):
    def workbook(self, temporary, worksheet, *, target='worksheets/data.xml', external='', extra=None):
        path = Path(temporary) / 'source.xlsx'
        namespace, relations = xlsx_inputs.SS_NS, xlsx_inputs.REL_NS
        parts = {
            'xl/workbook.xml': f'''<workbook xmlns="{namespace}" xmlns:r="{relations}"><sheets>
<sheet state="hidden" r:id="rId1"/><sheet r:id="rId2"/><sheet r:id="rId3"/>
</sheets></workbook>''',
            'xl/_rels/workbook.xml.rels': f'''<Relationships xmlns="{xlsx_inputs.PACKAGE_REL_NS}">
<Relationship Id="rId1" Type="{relations}/worksheet" Target="worksheets/hidden.xml"/>
<Relationship Id="rId2" Type="{relations}/worksheet" Target="{target}" {external}/>
<Relationship Id="rId3" Type="{relations}/worksheet" Target="worksheets/other.xml"/>
<Relationship Id="rId4" Type="{relations}/sharedStrings" Target="/xl/sharedStrings.xml"/>
</Relationships>''',
            'xl/sharedStrings.xml': f'''<sst xmlns="{namespace}"><si><r><t>00</t></r><r><t>17</t></r></si>
<si><t xml:space="preserve"> пробел </t></si></sst>''',
            'xl/worksheets/data.xml': f'<worksheet xmlns="{namespace}"><sheetData>{worksheet}</sheetData></worksheet>',
        }
        parts.update(extra or {})
        with ZipFile(path, 'w', compression=ZIP_DEFLATED) as archive:
            for name, content in parts.items():
                archive.writestr(name, content)
        return path

    def test_selects_first_visible_sheet_and_preserves_positions(self):
        with TemporaryDirectory() as temporary:
            path = self.workbook(temporary, '''<row r="1">
<c r="A1" t="s"><v>0</v></c><c r="C1" t="inlineStr"><is><t>Размер</t></is></c><c r="D1"/>
</row><row r="3"><c r="B3" t="s"><v>1</v></c><c r="C3"><v>1.200E-2</v></c></row>''')
            self.assertEqual(xlsx_inputs.rows(path), [['0017', '', 'Размер', ''], ['', '', '', ''],
                                                     ['', ' пробел ', '1.200E-2', '']])

    def test_rejects_formula_even_if_cached(self):
        with TemporaryDirectory() as temporary:
            path = self.workbook(temporary, '<row r="1"><c r="A1"><f>1+1</f><v>2</v></c></row>')
            with self.assertRaisesRegex(ValueError, 'ячейке A1 есть формула'):
                xlsx_inputs.rows(path)

    def test_limits_and_external_references_are_rejected(self):
        with TemporaryDirectory() as temporary:
            path = self.workbook(temporary, '<row r="5002"><c r="A5002"><v>1</v></c></row>')
            with self.assertRaisesRegex(ValueError, 'максимум 5001'):
                xlsx_inputs.rows(path)
            path = self.workbook(temporary, '', target='https://example.invalid/table.xml', external='TargetMode="External"')
            with self.assertRaisesRegex(ValueError, 'внутри книги XLSX'):
                xlsx_inputs.rows(path)
            path = self.workbook(temporary, '', extra={'xl/worksheets/data.xml': b'\x00' * (xlsx_inputs.MAX_XML_BYTES + 1)})
            with self.assertRaisesRegex(ValueError, 'часть XLSX превышает 8 МиБ'):
                xlsx_inputs.rows(path)
