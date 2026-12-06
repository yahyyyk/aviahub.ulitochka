import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from inputs import word


class WordInputTests(unittest.TestCase):
    def package(self, payload, declared_size=None):
        archive = Mock()
        part = Mock(filename='word/document.xml', file_size=declared_size)
        part.filename = 'word/document.xml'
        part.file_size = len(payload) if declared_size is None else declared_size
        archive.infolist.return_value = [part]
        stream = Mock()
        stream.read.return_value = payload
        archive.open.return_value = nullcontext(stream)
        return archive, stream

    def test_reads_bounded_and_accepts_utf16_document(self):
        archive, stream = self.package('<?xml version="1.0" encoding="UTF-16"?><document/>'.encode('utf-16'))
        with patch('inputs.ZipFile', return_value=nullcontext(archive)):
            self.assertEqual(word(Path('input.docx')).tag, 'document')
        stream.read.assert_called_once_with(4_000_001)

    def test_rejects_resource_over_limit_using_bounded_stream(self):
        archive, stream = self.package(b' ' * 4_000_001, declared_size=4_000_000)
        with patch('inputs.ZipFile', return_value=nullcontext(archive)):
            with self.assertRaisesRegex(ValueError, 'слишком большой XML'):
                word(Path('input.docx'))
        stream.read.assert_called_once_with(4_000_001)

    def test_rejects_declaration_before_parsing(self):
        archive, _ = self.package('<!DOCTYPE document><document/>'.encode('utf-16-le'))
        with patch('inputs.ZipFile', return_value=nullcontext(archive)):
            with self.assertRaisesRegex(ValueError, 'недопустимый заголовок XML'):
                word(Path('input.docx'))
