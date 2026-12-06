"""Measure analytic STEP edge bounds and verify lexical isolation of metadata."""

from math import sqrt
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'app'))

from geometry import Step, envelope
from part_3d import build


NP01 = PROJECT / 'data/parts/NP-01/NP-01.step'
SYN04 = PROJECT / 'data/parts/SYN-04/SYN-04.step'


class GeometryBoundsTests(unittest.TestCase):
    def test_spring_bounds_include_full_circles(self):
        spring = Step(SYN04)
        self.assertEqual([round(high - low, 8) for low, high in spring.box], [50, 50, 120])
        self.assertEqual(build(spring)['bounds'], spring.box)

    def test_rotated_ellipse_includes_only_its_arc_extrema(self):
        model = Step.__new__(Step)
        diagonal = sqrt(2)
        model.edge_bounds = {}
        model.entities = {
            1: ('CARTESIAN_POINT', "'',(0,0,0)"),
            2: ('DIRECTION', "'',(0,0,1)"),
            3: ('DIRECTION', "'',(1,1,0)"),
            4: ('AXIS2_PLACEMENT_3D', "'',#1,#2,#3"),
            5: ('ELLIPSE', "'',#4,4,2"),
            6: ('CARTESIAN_POINT', f"'',({2 * diagonal},{2 * diagonal},0)"),
            7: ('CARTESIAN_POINT', f"'',({-diagonal},{diagonal},0)"),
            8: ('VERTEX_POINT', "'',#6"),
            9: ('VERTEX_POINT', "'',#7"),
            10: ('EDGE_CURVE', "'',#8,#9,#5,.T."),
            11: ('TRIMMED_CURVE', "'',#5,(PARAMETER_VALUE(0.)),(PARAMETER_VALUE(1.570796)),.F.,.PARAMETER."),
            12: ('EDGE_CURVE', "'',#8,#9,#11,.T."),
        }
        short = envelope(model.edge_points_for_bounds(10))
        long = envelope(model.edge_points_for_bounds(12))
        for actual, expected in zip(short[0] + short[1], [-diagonal, 2 * diagonal, diagonal, sqrt(10)]):
            self.assertAlmostEqual(actual, expected)
        for actual, expected in zip(long[0] + long[1], [-sqrt(10), sqrt(10), -sqrt(10), 2 * diagonal]):
            self.assertAlmostEqual(actual, expected)

    def test_step_metadata_cannot_insert_entities_or_relabel_metre_geometry(self):
        source = NP01.read_text().replace("ADVANCED_FACE(''", "ADVANCED_FACE('face);1 ''#777'' /* note */'", 1)
        source = source.replace('DATA;', "DATA; /* #99999 = MANIFOLD_SOLID_BREP('',#16); */", 1)
        with TemporaryDirectory() as folder:
            step = Path(folder) / 'part.step'
            step.write_text(source)
            self.assertEqual(Step(step).box, [[0, 104], [0, 68], [0, 16]])
            source = source.replace('SI_UNIT(.MILLI.,.METRE.)', 'SI_UNIT($,.METRE.)')
            source = source.replace('DATA;', "DATA; /* SI_UNIT(.MILLI.,.METRE.) */\n"
                                             "#99998=(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.));", 1)
            step.write_text(source)
            with self.assertRaisesRegex(ValueError, 'единицами длины в мм'):
                Step(step)


if __name__ == '__main__':
    unittest.main()
