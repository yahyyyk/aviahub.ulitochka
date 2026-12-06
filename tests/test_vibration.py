import math
import sys
import tempfile
import unittest
from array import array
from pathlib import Path
from struct import pack_into

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from vibration import analyze, analyze_windows, velocity_metrics
from vibration_dat import CHANNEL_BLOCK, CHANNEL_BLOCK_OFFSET, CHANNEL_SECTION, DAT_SIGNATURE, DAT_TRAILER
from vibration_levels import resolve_scale, rms_intervals, rms_level, scale_query


class VibrationLevelsTest(unittest.TestCase):
    def test_assignment_scale_boundaries_and_labels(self):
        scale = resolve_scale({'scale': 'task'}, [10, 5000])
        self.assertEqual(scale_query(scale), '?scale=task')
        self.assertEqual([(key, lower, upper) for key, _, lower, upper in rms_intervals(scale)], [
            ('task_a', 0, 1.1), ('task_b', 1.1, 2.8),
            ('task_c', 2.8, 7.1), ('task_d', 7.1, None),
        ])
        for reading, level in ((0, 'task_a'), (1.099, 'task_a'), (1.1, 'task_b'),
                               (2.799, 'task_b'), (2.8, 'task_c'), (7.099, 'task_c'), (7.1, 'task_d')):
            with self.subTest(reading=reading):
                self.assertEqual(rms_level(reading, scale), level)
        self.assertIsNone(resolve_scale({'scale': ''}, [10, 5000]))
        self.assertEqual(scale_query(None), '?scale=')

    def test_exact_zone_boundaries(self):
        scale = resolve_scale({'scale': 'custom', 'warning': '1,4', 'critical': '2.8'}, [10, 2000])
        for reading, level in ((0, 'normal'), (1.39, 'normal'), (1.4, 'elevated'),
                               (2.79, 'elevated'), (2.8, 'critical'), (3, 'critical')):
            with self.subTest(reading=reading):
                self.assertEqual(rms_level(reading, scale), level)
        self.assertIsNone(rms_level(float('nan'), scale))
        self.assertIsNone(rms_level(0, None))
        self.assertEqual(scale_query(scale), '?scale=custom&warning=1.4&critical=2.8')

    def test_reference_scale_requires_compatible_band_and_confirmation(self):
        fields = {'scale': 'spindle-low', 'confirmed': '1'}
        scale = resolve_scale(fields, [10, 5000])
        self.assertEqual((scale['warning'], scale['critical']), (1.1, 1.8))
        self.assertEqual(scale_query(scale), '?scale=spindle-low&confirmed=1')
        with self.assertRaisesRegex(ValueError, 'Подтвердите'):
            resolve_scale({'scale': 'spindle-high'}, [10, 5000])
        with self.assertRaisesRegex(ValueError, '10–5000'):
            resolve_scale(fields, [10, 1000])
        with self.assertRaises(ValueError):
            resolve_scale({'scale': 'custom', 'warning': '2', 'critical': '1'}, [10, 5000])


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

    def test_analysis_uses_strict_threshold_and_measured_intervals(self):
        windows = [
            dict(start_s=.3, end_s=1.3, rms=3., peak=9., crest=3.),
            dict(start_s=1.3, end_s=2.3, rms=2., peak=8., crest=4.),
            dict(start_s=2.3, end_s=3.3, rms=1., peak=6., crest=6.),
            dict(start_s=3.3, end_s=4.3, rms=0., peak=0., crest=None),
            dict(start_s=4.3, end_s=5.3, rms=1., peak=1., crest=float('nan')),
            dict(start_s=5.3, end_s=6.3, rms=1., peak=float('inf'), crest=5.),
            dict(start_s=6.3, end_s=6.8, rms=2., peak=10., crest=5., partial=True),
        ]
        analysis = analyze_windows(windows)
        self.assertEqual(analysis['window_count'], 7)
        self.assertEqual(analysis['valid_velocity_count'], 6)
        self.assertEqual(analysis['valid_crest_count'], 4)
        self.assertEqual(analysis['above_threshold_count'], 3)
        self.assertEqual(analysis['above_threshold_share'], .75)
        self.assertEqual(analysis['partial_window_count'], 1)
        self.assertAlmostEqual(analysis['coverage_s'], 5.5)
        self.assertEqual(analysis['max_rms']['index'], 1)
        self.assertEqual(analysis['max_peak']['index'], 7)
        self.assertEqual(analysis['max_crest']['index'], 3)
        self.assertEqual([window['index'] for window in analysis['above_threshold']], [2, 3, 7])
        self.assertEqual(analysis['above_threshold_runs'], [
            dict(start_index=2, end_index=3, start_s=1.3, end_s=3.3, window_count=2),
            dict(start_index=7, end_index=7, start_s=6.3, end_s=6.8, window_count=1),
        ])

    def test_analysis_without_factors_leaves_the_share_undefined(self):
        analysis = analyze_windows([dict(start_s=.3, end_s=.7, rms=0., peak=0., crest=None, partial=True)])
        self.assertEqual(analysis['above_threshold_count'], 0)
        self.assertIsNone(analysis['above_threshold_share'])
        self.assertIsNone(analysis['max_crest'])
        self.assertEqual(analysis['max_rms']['rms'], 0.)

    def test_fractional_window_sizes_do_not_create_false_partial_windows(self):
        for sample_count in (20, 22):
            rate = sample_count / 6
            with self.subTest(rate=rate):
                _, windows = velocity_metrics([1.] * sample_count, rate, 1, rate, 0)
                self.assertEqual(len(windows), 6)
                self.assertAlmostEqual(windows[-1]['end_s'], 6.)
                self.assertFalse(any(window['partial'] for window in windows))

                _, windows = velocity_metrics([1.] * (sample_count + 1), rate, 1, rate, 0)
                self.assertEqual(len(windows), 7)
                self.assertAlmostEqual(windows[-1]['start_s'], 6.)
                self.assertTrue(windows[-1]['partial'])
