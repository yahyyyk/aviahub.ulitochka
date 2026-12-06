import math
import sys
import tempfile
import unittest
from array import array
from pathlib import Path
from struct import pack_into

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from vibration import analyze
from vibration_dat import CHANNEL_BLOCK, CHANNEL_BLOCK_OFFSET, CHANNEL_SECTION, DAT_SIGNATURE, DAT_TRAILER


class VibrationTest(unittest.TestCase):
    def create_recording(self, path, samples):
        header = bytearray(CHANNEL_BLOCK_OFFSET)
        header[:len(DAT_SIGNATURE)] = DAT_SIGNATURE
        header[-len(CHANNEL_SECTION):] = CHANNEL_SECTION
        header[16] = 1
        pack_into('<H', header, 18, 52)
        if sys.byteorder == 'big':
            samples.byteswap()
        with path.open('wb') as stream:
            stream.write(header)
            stream.write(CHANNEL_BLOCK.pack(0xA1, CHANNEL_BLOCK.size + 8 * len(samples), len(samples)))
            samples.tofile(stream)
            stream.write(DAT_TRAILER)

    def test_sine_peak_and_rms_exclude_filter_edges(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'sine.dat'
            rate, frequency = 10_000, 100
            data = array('d', (0.45 + 0.0039 * math.sin(2 * math.pi * frequency * index / rate)
                               for index in range(4 * rate)))
            self.create_recording(path, data)
            raw = analyze(path, path.name, {})
            self.assertIsNone(raw['sample_rate_hz'])
            self.assertIsNone(raw['channels']['A']['metrics'])
            self.assertEqual(raw['suggested_period_us'], 30)

            result = analyze(path, path.name, {'period': '100', 'sensitivity_a': '3,9', 'high': '2000'})
            summary = result['channels']['A']
            expected_peak = 1000 / (2 * math.pi * frequency)
            self.assertEqual(result['sample_period_source'], 'manual')
            self.assertAlmostEqual(summary['metrics']['peak'], expected_peak, delta=.002)
            self.assertAlmostEqual(summary['metrics']['rms'], expected_peak / math.sqrt(2), delta=.002)
            self.assertAlmostEqual(summary['metrics']['crest'], math.sqrt(2), delta=.002)
            self.assertEqual(summary['windows'][0]['start_s'], .3)
            self.assertEqual(summary['windows'][-1]['end_s'], 3.7)
            self.assertTrue(summary['windows'][-1]['partial'])

    def test_constant_signal_has_no_crest_factor(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'constant.dat'
            self.create_recording(path, array('d', [0.45]) * 10_000)
            result = analyze(path, path.name, {'period': '100', 'sensitivity_a': '3.9', 'high': '2000'})
            self.assertEqual(result['channels']['A']['metrics'], {'rms': 0.0, 'peak': 0.0, 'crest': None})
