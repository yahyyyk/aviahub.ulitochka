"""Read planar and cylindrical STEP B-rep topology for NP guide plates."""

import math
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

EPS = 1e-5
ENTITY = re.compile(r'#(\d+)\s*=\s*(.+)', re.S)
SIMPLE_ENTITY = re.compile(r'([A-Z][A-Z0-9_]*)\s*\((.*)\)', re.S)
STEP_DELIMITER = re.compile(r"""['";]|/\*""")
UNIT_LIST = re.compile(r'\bGLOBAL_UNIT_ASSIGNED_CONTEXT\s*\(\s*\(([^()]*)\)\s*\)')
WRAPPED_CURVES = {'SURFACE_CURVE', 'SEAM_CURVE', 'TRIMMED_CURVE'}
CONIC_CURVES = {'CIRCLE', 'ELLIPSE'}
REF = re.compile(r'#(\d+)')
FEATURE_TYPES = {'сквозное отверстие': 'hole', 'глухой карман': 'pocket',
                 'продольный уступ': 'ledge', 'цилиндрическая ступень': 'counterbore',
                 'глухое отверстие': 'blind_hole', 'глухое отверстие снизу': 'blind_hole',
                 'боковое глухое отверстие': 'blind_hole', 'наклонное глухое отверстие': 'blind_hole'}


def eq(a, b):
    return abs(a - b) <= EPS


def num(value):
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def envelope(points):
    return [[min(axis), max(axis)] for axis in zip(*points)]


def unit(vector):
    length = math.hypot(*vector)
    return [component / length for component in vector] if length and math.isfinite(length) else None


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def subtract(a, b):
    return [x - y for x, y in zip(a, b)]


def radial_distance(point, origin, axis):
    displacement = subtract(point, origin)
    axial = dot(displacement, axis)
    return math.hypot(*(value - axial * component for value, component in zip(displacement, axis)))


def parallel(a, b):
    return math.hypot(*subtract(a, b)) <= EPS or math.hypot(*(x + y for x, y in zip(a, b))) <= EPS


def step_statements(source):
    """Split Part 21 records after dropping comments and opaque string contents."""
    pieces = []
    position = 0
    while match := STEP_DELIMITER.search(source, position):
        pieces.append(source[position:match.start()])
        position = match.end()
        if match[0] == ';':
            yield ''.join(pieces).strip()
            pieces.clear()
            continue
        if match[0] == '/*':
            end = source.find('*/', position)
            if end < 0:
                raise ValueError('Незакрытый комментарий STEP')
            position = end + 2
            pieces.append(' ')
            continue
        quote = match[0]
        while True:
            end = source.find(quote, position)
            if end < 0:
                raise ValueError('Незакрытая строка STEP')
            position = end + 1
            if quote != "'" or source[position:position + 1] != quote:
                break
            position += 1
        pieces.append(quote * 2)


def step_entities(source):
    entities = {}
    in_data = False
    for statement in step_statements(source):
        if statement == 'DATA' or statement.startswith('DATA('):
            in_data = True
        elif statement == 'ENDSEC':
            in_data = False
        elif in_data and statement.startswith('#'):
            match = ENTITY.fullmatch(statement)
            if match is None:
                raise ValueError('Некорректная запись сущности STEP')
            identity, contents = int(match[1]), match[2].strip()
            if identity in entities:
                raise ValueError(f'Дублирующаяся сущность STEP #{identity}')
            simple = SIMPLE_ENTITY.fullmatch(contents)
            entities[identity] = (simple[1], simple[2]) if simple else ('', contents)
    return entities


class Step:
    def __init__(self, path):
        self.path = Path(path)
        data = self.path.read_text(encoding='utf-8-sig', errors='strict')
        self.entities = step_entities(data)
        solids = [i for i, (kind, _) in self.entities.items() if kind == 'MANIFOLD_SOLID_BREP']
        if len(solids) != 1:
            raise ValueError(f'{self.path.name}: ожидается одно твердое B-rep тело')
        solid, = solids
        if not self.uses_millimetres(solid):
            raise ValueError(f'{self.path.name}: в MVP поддерживается STEP с единицами длины в мм')
        shell, = self.refs(solid)
        self.edge_bounds = {}
        self.faces = {i: self.face(i) for i in self.refs(shell)}
        self.box = envelope([corner for f in self.faces.values() for corner in zip(*f['box'])])
        self.edge_faces = defaultdict(set)
        for face_id, face in self.faces.items():
            for edge in face['edges']:
                self.edge_faces[edge].add(face_id)
        for face_id, face in self.faces.items():
            face['neighbors'] = sorted(set.union(*(self.edge_faces[edge] for edge in face['edges'])) - {face_id})

    def refs(self, i):
        return [int(value) for value in REF.findall(self.entities[i][1])]

    def uses_millimetres(self, solid):
        contexts = set()
        for identity, (kind, _) in self.entities.items():
            if kind not in {'ADVANCED_BREP_SHAPE_REPRESENTATION', 'SHAPE_REPRESENTATION'}:
                continue
            refs = self.refs(identity)
            if refs and solid in refs[:-1]:
                contexts.add(refs[-1])
        if not contexts:
            return False
        for context in contexts:
            assignment = UNIT_LIST.search(self.entities.get(context, ('', ''))[1])
            if assignment is None:
                return False
            units = [self.entities.get(int(identity), ('', ''))[1] for identity in REF.findall(assignment[1])]
            length_units = [re.sub(r'\s+', '', args) for args in units if re.search(r'\bLENGTH_UNIT\s*\(', args)]
            if len(length_units) != 1:
                return False
            metric = re.findall(r'(?<=\))SI_UNIT\(([^()]*)\)', length_units[0])
            if metric != ['.MILLI.,.METRE.']:
                return False
        return True

    def edge_points_for_bounds(self, edge):
        if edge not in self.edge_bounds:
            first, last = edge_vertices(self, edge)
            curve, _ = curve_reference(self, edge)
            points = [first, last]
            if self.entities[curve][0] in CONIC_CURVES:
                arc = conic_arc(self, edge, first, last)
                if arc is None:
                    raise ValueError(f'{self.path.name}: некорректная дуга STEP на ребре #{edge}')
                points.extend(arc.extrema())
            self.edge_bounds[edge] = points
        return self.edge_bounds[edge]

    def vector(self, i):
        match = re.search(r'\(([^()]*)\)$', self.entities[i][1])
        return [round(float(s), 9) for s in match[1].split(',')]

    def face(self, i):
        boundaries, surface = self.refs(i)[:-1], self.refs(i)[-1]
        bounds = [
            {'outer': self.entities[bound][0] == 'FACE_OUTER_BOUND',
             'edges': [self.refs(o)[0] for o in self.refs(self.refs(bound)[0])]}
            for bound in boundaries
        ]
        edges = sorted({edge for bound in bounds for edge in bound['edges']})
        points = [point for edge in edges for point in self.edge_points_for_bounds(edge)]
        kind, arguments = self.entities[surface]
        if kind not in {'PLANE', 'CYLINDRICAL_SURFACE'}:
            raise ValueError(f'{self.path.name}: поверхность {kind} #{surface} вне семейства плоских NP')
        placement = self.refs(surface)[0]
        location, axis, *_ = self.refs(placement)
        direction = unit(self.vector(axis))
        if direction is None:
            raise ValueError(f'{self.path.name}: нулевая или некорректная ось поверхности #{surface}')
        radius = float(arguments.rsplit(',', 1)[-1]) if kind == 'CYLINDRICAL_SURFACE' else None
        if radius is not None and (not math.isfinite(radius) or radius <= 0):
            raise ValueError(f'{self.path.name}: некорректный радиус поверхности #{surface}')
        same_sense = {'.T.': True, '.F.': False}.get(self.entities[i][1].rsplit(',', 1)[-1].strip())
        return {'id': i, 'surface': surface, 'type': kind, 'location': self.vector(location),
                'direction': direction, 'edges': edges, 'box': envelope(points), 'radius': radius,
                'bounds': bounds, 'same_sense': same_sense}


def feature(kind, ids, **values):
    return {'kind': kind, 'step_ids': sorted(ids), **values}


def edge_vertices(model, edge):
    return [model.vector(model.refs(vertex)[0]) for vertex in model.refs(edge)[:2]]


def curve_reference(model, edge):
    curve = model.refs(edge)[-1]
    sense = model.entities[edge][1].rsplit(',', 1)[-1].strip()
    direction = {'.T.': 1, '.F.': -1}.get(sense)
    seen = set()
    while model.entities[curve][0] in WRAPPED_CURVES:
        if curve in seen:
            raise ValueError(f'Циклическая ссылка на кривую STEP #{curve}')
        seen.add(curve)
        kind, arguments = model.entities[curve]
        if kind == 'TRIMMED_CURVE':
            trim = re.search(r',\s*(\.T\.|\.F\.)\s*,\s*\.[A-Z]+\.\s*$', arguments)
            if trim is None:
                raise ValueError(f'Не указана ориентация обрезки STEP #{curve}')
            if direction is not None and trim[1] == '.F.':
                direction *= -1
        curve = model.refs(curve)[0]
    return curve, direction


def round_curve(model, edge):
    curve, _ = curve_reference(model, edge)
    kind, arguments = model.entities[curve]
    if kind not in CONIC_CURVES:
        return None
    location, axis, *directions = model.refs(model.refs(curve)[0])
    direction = unit(model.vector(axis))
    if direction is None:
        return None
    reference = unit(model.vector(directions[0])) if directions else None
    if kind == 'CIRCLE':
        major = minor = float(arguments.rsplit(',', 1)[-1])
    else:
        major, minor = map(float, arguments.rsplit(',', 2)[-2:])
        if reference is None:
            return None
    if not all(math.isfinite(value) and value > 0 for value in (major, minor)):
        return None
    return {'center': model.vector(location), 'normal': direction, 'major': major, 'minor': minor,
            'reference': reference}


@dataclass(frozen=True)
class ConicArc:
    center: list
    axis_x: list
    axis_y: list
    start: float
    direction: int
    sweep: float

    def point(self, phase):
        cosine, sine = math.cos(phase), math.sin(phase)
        return [origin + u * cosine + v * sine for origin, u, v in zip(self.center, self.axis_x, self.axis_y)]

    def extrema(self):
        for u, v in zip(self.axis_x, self.axis_y):
            if not u and not v:
                continue
            phase = math.atan2(v, u)
            for candidate in (phase, phase + math.pi):
                offset = ((candidate - self.start) * self.direction) % math.tau
                if offset <= self.sweep + 1e-12:
                    yield self.point(candidate)


def conic_arc(model, edge, first, last):
    profile = round_curve(model, edge)
    _, direction = curve_reference(model, edge)
    if not profile or direction is None:
        return None
    center, normal = profile['center'], profile['normal']
    radius, minor = profile['major'], profile['minor']
    reference = profile['reference'] or ((1, 0, 0) if abs(normal[0]) <= 0.8 else (0, 1, 0))
    axial = dot(reference, normal)
    axis_x = unit(subtract(reference, [axial * n for n in normal]))
    if axis_x is None:
        return None
    a, b, c = normal
    x, y, z = axis_x
    axis_y = (b * z - c * y, c * x - a * z, a * y - b * x)

    def parameter(point):
        vector = subtract(point, center)
        if abs(dot(vector, normal)) > EPS:
            return None
        u, v = dot(vector, axis_x) / radius, dot(vector, axis_y) / minor
        if not math.isclose(math.hypot(u, v), 1.0, rel_tol=EPS, abs_tol=EPS):
            return None
        return math.atan2(v, u)

    start, end = parameter(first), parameter(last)
    if start is None or end is None:
        return None
    sweep = math.tau if math.dist(first, last) <= EPS else ((end - start) * direction) % math.tau
    return ConicArc(center, [u * radius for u in axis_x], [v * minor for v in axis_y], start, direction, sweep)


def ring_wall_ids(model, plane, edges):
    walls = set()
    for edge in edges:
        neighbors = model.edge_faces[edge] - {plane['id']}
        if len(neighbors) != 1:
            return ()
        wall_id, = neighbors
        wall = model.faces[wall_id]
        if wall['radius'] is None or wall['same_sense'] is not False:
            return ()
        walls.add(wall_id)
    return tuple(sorted(walls))


def ring_on_cylinder(ring, wall, normal):
    axis = wall['direction']
    cosine = abs(dot(axis, normal))
    if (cosine <= EPS or not parallel(ring['normal'], normal)
            or not eq(ring['minor'], wall['radius'])
            or not eq(ring['major'], wall['radius'] / cosine)
            or radial_distance(ring['center'], wall['location'], axis) > EPS):
        return False
    if ring['reference'] is not None and not eq(ring['major'], ring['minor']):
        along_axis = dot(axis, normal)
        projection = unit([a - along_axis * n for a, n in zip(axis, normal)])
        return projection is not None and parallel(projection, ring['reference'])
    return True


def bore_end_rings(model):
    """Match complete circular or elliptical loops on planes to inward cylinder walls."""
    groups = defaultdict(list)
    for plane in model.faces.values():
        if plane['type'] != 'PLANE' or plane['same_sense'] is None:
            continue
        bounds = plane['bounds']
        for bound in bounds:
            if len(bounds) == 1:
                role = 'disk'
            elif not bound['outer'] and any(other['outer'] for other in bounds):
                role = 'opening'
            else:
                continue
            walls = ring_wall_ids(model, plane, bound['edges'])
            if not walls:
                continue
            normal = plane['direction']
            profiles = [round_curve(model, edge) for edge in bound['edges']]
            first = profiles[0]
            if first is None or any(profile is None or math.dist(profile['center'], first['center']) > EPS
                                    for profile in profiles):
                continue
            if (not eq(dot(subtract(first['center'], plane['location']), normal), 0)
                    or not all(ring_on_cylinder(profile, model.faces[wall], normal)
                               for profile in profiles for wall in walls)):
                continue
            orientation = 1 if plane['same_sense'] else -1
            groups[walls].append({'role': role, 'center': first['center'], 'face': plane['id'],
                                  'normal': [orientation * component for component in normal]})
    return groups


def opening_side(model, point, normal):
    """Classify the entry surface, independently of the bore axis."""
    for axis, component in enumerate(normal):
        if not eq(abs(component), 1):
            continue
        high = component > 0
        if not eq(point[axis], model.box[axis][int(high)]):
            return 'internal'
        return ('top' if high else 'bottom') if axis == 2 else 'side'
    return 'inclined'


def blind_holes(model):
    holes = []
    for wall_ids, rings in bore_end_rings(model).items():
        if len(rings) != 2 or {ring['role'] for ring in rings} != {'disk', 'opening'}:
            continue
        opening = next(ring for ring in rings if ring['role'] == 'opening')
        end = next(ring for ring in rings if ring['role'] == 'disk')
        entry, floor = opening['center'], end['center']
        axis = unit(subtract(floor, entry))
        if axis is None or math.dist(entry, floor) <= EPS or dot(opening['normal'], axis) >= -EPS:
            continue
        if not eq(dot(end['normal'], axis), -1):
            continue
        walls = [model.faces[wall] for wall in wall_ids]
        if any(not parallel(axis, wall['direction']) or not eq(wall['radius'], walls[0]['radius']) for wall in walls):
            continue
        depth = math.dist(entry, floor)
        angle = math.degrees(math.atan2(math.hypot(*axis[:2]), abs(axis[2])))
        side = opening_side(model, entry, opening['normal'])
        radius = walls[0]['radius']
        xyz = ', '.join(f'{value:g}' for value in entry)
        direction = ', '.join(f'{value:.4g}' for value in axis)
        evidence = (f"вход #{opening['face']} в ({xyz}) мм, глухое дно #{end['face']}, "
                    f"ось ({direction}), Ø{2 * radius:g} мм, глубина по оси {depth:g} мм")
        holes.append(feature(
            'blind_hole', [*wall_ids, opening['face'], end['face']],
            x=entry[0], y=entry[1], z=entry[2], entry_mm=entry, end_mm=floor, axis=axis,
            entry_face=opening['face'], end_face=end['face'], entry_normal=opening['normal'],
            wall_faces=list(wall_ids),
            side=side, through=False, diameter=2 * radius, radius=radius, depth=depth,
            axis_angle_deg=angle, evidence=evidence
        ))
    return holes


def extract(model):
    mx, my, mz = model.box
    z0, z1 = mz
    faces = model.faces
    details = []
    pockets, bores, lips = [], [], []
    horizontal = [f for f in faces.values() if f['type'] == 'PLANE' and eq(abs(f['direction'][2]), 1)]
    for floor in horizontal:
        z = floor['location'][2]
        if not z0 + EPS < z < z1 - EPS:
            continue
        x, y, _ = floor['box']
        sides = [faces[i] for i in floor['neighbors'] if eq(faces[i]['box'][2][1], z1)]
        arcs = [f for f in sides if f['radius'] is not None]
        walls = [f for f in sides if f['type'] == 'PLANE' and eq(f['direction'][2], 0)]
        if x[0] > mx[0] + EPS and x[1] < mx[1] - EPS and y[0] > my[0] + EPS and y[1] < my[1] - EPS and walls:
            valid_arcs = [arc for arc in arcs if len({wall['id'] for wall in walls} & set(arc['neighbors'])) >= 2]
            radii = sorted({q['radius'] for q in valid_arcs})
            pockets.append(feature('pocket', [floor['id'], *(q['id'] for q in walls + valid_arcs)],
                                   x=sum(x)/2, y=sum(y)/2, z=z, side='top', width=x[1]-x[0], length=y[1]-y[0],
                                   depth=z1-z, radii=radii, rectangle=[x[0], y[0], x[1], y[1]],
                                   evidence=f"дно #{floor['id']}, {len(walls)} стенки, дуги переходов {[q['id'] for q in valid_arcs]}"))
        if eq(x[1], mx[1]) and eq(y[0], my[0]) and eq(y[1], my[1]):
            interior = [f for f in walls if eq(f['location'][0], x[0]) and eq(abs(f['direction'][0]), 1)]
            if interior:
                lips.append(feature('ledge', [floor['id'], *[p['id'] for p in interior]], x=x[0], z=z, side='top',
                                    width=x[1]-x[0], depth=z1-z, evidence='горизонтальная площадка и соседняя стенка у Xmax'))
    blind = blind_holes(model)
    blind_walls = {wall for bore in blind for wall in bore['wall_faces']}
    bore_faces = {ident for bore in blind for ident in bore['step_ids']}
    for face in faces.values():
        if face['id'] not in bore_faces:
            if not any(eq(abs(value), 1) for value in face['direction']):
                raise ValueError(f"{model.path.name}: ось поверхности #{face['surface']} не параллельна X, Y или Z")
            if face['radius'] is not None and not eq(abs(face['direction'][2]), 1):
                raise ValueError(f"{model.path.name}: цилиндр #{face['surface']} расположен вне оси Z")
        r = face['radius']
        if r is None or face['id'] in blind_walls or not eq(abs(face['direction'][2]), 1):
            continue
        x, y, _ = face['location']
        bottom, top = face['box'][2]
        neighbors = [faces[i] for i in face['neighbors']]
        flat = [p for p in neighbors if p in horizontal]
        side_planes = [p for p in neighbors if p['type'] == 'PLANE' and eq(p['direction'][2], 0)]
        circles = [e for e in face['edges'] if model.entities[curve_reference(model, e)[0]][0] == 'CIRCLE']
        closed_rings = [e for e in circles if model.refs(e)[0] == model.refs(e)[1]]
        evidence = f"ось ({x:g}; {y:g}), Ø{2*r:g}, грани по кромкам {[p['id'] for p in neighbors]}"
        if side_planes:
            details.append(feature('fillet', [face['id']], x=x, y=y, radius=r, z_range=[bottom, top], evidence=evidence))
        elif len(closed_rings) >= 2 and len(flat) >= 2:
            bores.append(feature('cylinder', [face['id']], x=x, y=y, radius=r, diameter=r*2,
                                 z_range=[bottom, top], depth=top-bottom, evidence=evidence))
    for bore in bores:
        lo, hi = bore['z_range']
        compatible = [other for other in bores if other is not bore and eq(bore['x'], other['x']) and eq(bore['y'], other['y'])]
        linked = lambda other: bool(set(faces[other['step_ids'][0]]['neighbors']) & set(faces[bore['step_ids'][0]]['neighbors']))
        lower_counterbore = any(linked(other) and lo > z0 + EPS and eq(other['z_range'][0], z0) and eq(other['z_range'][1], lo)
                               and other['diameter'] > bore['diameter'] for other in compatible)
        narrower_shaft = next((other for other in compatible if linked(other) and eq(other['z_range'][0], hi)
                               and eq(other['z_range'][1], z1) and other['diameter'] < bore['diameter']), None)
        if eq(hi, z1) and (eq(lo, z0) or lower_counterbore):
            bore.update(kind='hole', side='top', through=True)
        elif eq(lo, z0) and narrower_shaft:
            bore.update(kind='counterbore', side='bottom', coaxial=True, paired_step_ids=narrower_shaft['step_ids'])
            bore['evidence'] += f"; сторона A, глубина {bore['depth']:g} мм, общая ось и кольцевая грань с #{narrower_shaft['step_ids'][0]}"
    return pockets + bores + lips + details + blind


def matches_blind_hole(feature, requirement, parameter, nominal):
    label = requirement['feature_type'].casefold()
    if label == 'глухое отверстие снизу' and feature['side'] != 'bottom':
        return False
    if label == 'боковое глухое отверстие' and feature['side'] != 'side':
        return False
    if label == 'наклонное глухое отверстие' and sum(not eq(value, 0) for value in feature['axis']) < 2:
        return False
    if parameter == 'угол_к_z':
        if nominal is None or not 0 <= nominal <= 90:
            return False
        # A02 may round the angle to its displayed precision.
        precision = Decimal(requirement['nominal_or_limit']).as_tuple().exponent
        tolerance = max(EPS, 0.5 * 10.0 ** min(precision, 0))
        return abs(feature['axis_angle_deg'] - nominal) <= tolerance
    if parameter == 'глубина_от_a' and feature['side'] != 'bottom':
        return False
    if parameter == 'глубина_от_верха' and feature['side'] != 'top':
        return False
    if parameter == 'глубина_от_b' and not (eq(feature['x'], 0) and eq(feature['entry_normal'][0], -1)):
        return False
    if parameter == 'глубина_от_c' and not (eq(feature['y'], 0) and eq(feature['entry_normal'][1], -1)):
        return False
    dimensions = {'диаметр': 'diameter', 'глубина': 'depth', 'глубина_от_a': 'depth',
                  'глубина_от_b': 'depth', 'глубина_от_c': 'depth', 'глубина_вдоль_оси': 'depth',
                  'глубина_от_верха': 'depth', 'x_оси': 'x', 'y_оси': 'y', 'z_оси': 'z'}
    key = dimensions.get(parameter)
    if key is not None:
        return nominal is not None and eq(feature[key], nominal)
    return parameter.endswith('макс')


def matches(feature, requirement):
    kind = feature['kind']
    parameter = requirement['parameter'].casefold()
    nominal = num(requirement['nominal_or_limit'])
    values = {'x': num(requirement['x_mm']), 'y': num(requirement['y_mm']), 'z': num(requirement['z_mm'])}
    for axis in ('x', 'y', 'z'):
        if axis in feature and values[axis] is not None and not eq(feature[axis], values[axis]):
            return False
    if kind == 'blind_hole':
        return matches_blind_hole(feature, requirement, parameter, nominal)
    if kind in {'hole', 'counterbore'}:
        if values['x'] is None or values['y'] is None:
            return False
        z = feature['z_range'][0 if kind == 'counterbore' else 1]
        if values['z'] is not None and not eq(z, values['z']):
            return False
    if nominal is None or parameter.endswith('макс'):
        return True
    key = {'диаметр': 'diameter', 'диаметр_ступени': 'diameter', 'глубина_от_a': 'depth',
           'глубина_от_верха': 'depth', 'ширина_от_торца_xmax': 'width', 'ширина_x': 'width',
           'длина_y': 'length', 'x_центра': 'x', 'x_оси': 'x', 'y_центра': 'y', 'y_оси': 'y'}.get(parameter)
    if parameter == 'радиус_скруглений':
        return len(feature.get('radii', [])) == 1 and eq(feature['radii'][0], nominal)
    return key is None or (key in feature and eq(feature[key], nominal))


def analyze(step_path, requirements):
    model = Step(step_path)
    features = extract(model)
    dims = [round(hi - lo, 7) for lo, hi in model.box]
    groups = defaultdict(list)
    for row in requirements:
        groups[row['element_id']].append(row)
    elements, questions = {}, []
    candidate_faces = set()
    for uid, group in groups.items():
        group_types = {r['feature_type'].casefold() for r in group}
        coordinates = '/'.join(filter(None, (group[0]['x_mm'], group[0]['y_mm'], group[0]['z_mm'])))
        if uid in {'A', 'B', 'C'} and 'базовая поверхность' in group_types:
            axis = {'A': 2, 'B': 0, 'C': 1}[uid]
            candidates = [feature('datum', [i], evidence=f'плоскость {uid} на нулевой отметке')
                          for i, f in model.faces.items() if f['type'] == 'PLANE' and eq(abs(f['direction'][axis]), 1)
                          and eq(f['location'][axis], 0)]
        elif 'габарит' in group_types:
            names = {'габарит_x': 0, 'габарит_y': 1, 'толщина_z': 2}
            valid = all(r['parameter'].casefold() in names and num(r['nominal_or_limit']) is not None and
                        eq(dims[names[r['parameter'].casefold()]], num(r['nominal_or_limit'])) for r in group)
            ids = [i for i, f in model.faces.items() if f['type'] == 'PLANE' and any(eq(abs(f['direction'][j]), 1) and
                   any(eq(f['location'][j], bound) for bound in model.box[j]) for j in range(3))]
            candidates = [feature('envelope', ids, evidence=f'ограничивающие плоскости STEP, {dims} мм')] if valid else []
        else:
            kinds = {FEATURE_TYPES[name] for name in group_types if name in FEATURE_TYPES}
            has_entry_point = all(any(num(row[f'{axis}_mm']) is not None for row in group) for axis in 'xyz')
            candidates = [f for f in features if f['kind'] in kinds
                          and (f['kind'] != 'blind_hole' or has_entry_point)
                          and all(matches(f, r) for r in group)]
            candidate_faces.update(tuple(f['step_ids']) for f in candidates)
        candidate_ids = [f['step_ids'] for f in candidates]
        if len(candidates) != 1:
            question = (f"{uid}, A02 {', '.join(r['requirement_id'] for r in group)}, координаты {coordinates or 'не заданы'}: "
                        f"к какой грани STEP относится элемент? Кандидаты {candidate_ids or 'не найдены'}. "
                        f"Подтвердите номинал, сторону и координаты, либо укажите номера граней." )
            questions.append(question)
            elements[uid] = {'status': 'ambiguous' if candidates else 'unmatched', 'candidates': candidate_ids,
                             'question': question, 'requirements': group}
        else:
            elements[uid] = {**candidates[0], 'status': 'matched', 'requirements': group}
    feature_names = {kind: name for name, kind in reversed(FEATURE_TYPES.items())}
    for detected in features:
        kind = detected['kind']
        if kind not in feature_names or tuple(detected['step_ids']) in candidate_faces:
            continue
        faces = ', '.join(f'#{face}' for face in detected['step_ids'])
        key = f'STEP {faces}'
        while key in elements:
            key += ' (без привязки A02)'
        name = feature_names[kind].capitalize()
        if kind == 'counterbore':
            name += ' со стороны A'
            missing = 'пределы диаметра, глубины и смещения оси, а также средства контроля'
        else:
            missing = 'требования к изготовлению, пределы годности и средства контроля'
        question = f'{name}, {key}. Какие строки A02 задают {missing} для этого элемента?'
        questions.append(question)
        elements[key] = {**detected, 'status': 'uncovered', 'question': question, 'requirements': []}
    return {'dimensions_mm': dims, 'bounds_mm': model.box, 'features': features, 'elements': elements,
            'questions': questions, 'faces': list(model.faces.values()), 'source': str(step_path)}
