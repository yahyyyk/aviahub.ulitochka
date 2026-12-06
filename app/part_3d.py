"""Interactive wireframe from the original three-dimensional STEP edges."""

import json
import math
from html import escape
from pathlib import Path

from geometry import EPS, Step, dot, envelope, round_curve, subtract, unit


POINT_BUDGET = 25_000
CURVE_TYPES = {'CIRCLE', 'ELLIPSE'}


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def edge_points(model, edge):
    start_id, end_id, curve_id = model.refs(edge)
    first = model.vector(model.refs(start_id)[0])
    last = model.vector(model.refs(end_id)[0])
    if model.entities[curve_id][0] in {'SURFACE_CURVE', 'SEAM_CURVE'}:
        # STEP keeps the actual spatial curve ahead of the surface parameter curves.
        curve_id = model.refs(curve_id)[0]
    kind = model.entities[curve_id][0]
    if kind == 'LINE':
        return [first, last]
    if kind not in CURVE_TYPES:
        return None

    profile = round_curve(model, edge)
    if not profile:
        return None
    radius, minor = profile['major'], profile['minor']
    if not all(math.isfinite(value) and value > 0 for value in (radius, minor)):
        return None
    center, normal = profile['center'], profile['normal']
    placement = model.refs(model.refs(curve_id)[0])
    reference = model.vector(placement[2]) if len(placement) > 2 else (
        (1, 0, 0) if abs(normal[0]) <= 0.8 else (0, 1, 0))
    axial = dot(reference, normal)
    axis_x = unit(subtract(reference, [axial * n for n in normal]))
    if not axis_x:
        return None
    axis_y = cross(normal, axis_x)

    def parameter(point):
        vector = subtract(point, center)
        if abs(dot(vector, normal)) > EPS:
            return None
        x, y = dot(vector, axis_x) / radius, dot(vector, axis_y) / minor
        if not math.isclose(math.hypot(x, y), 1.0, rel_tol=1e-5, abs_tol=EPS):
            return None
        return math.atan2(y, x)

    start, end = parameter(first), parameter(last)
    sense = model.entities[edge][1].rsplit(',', 1)[-1].strip()
    if start is None or end is None or sense not in {'.T.', '.F.'}:
        return None
    direction = 1 if sense == '.T.' else -1
    sweep = math.tau if math.dist(first, last) <= EPS else ((end - start) * direction) % math.tau
    # Keep both the angular step and the nominal chord error small on curved edges.
    step = min(math.pi / 18, 2 * math.acos(max(0, 1 - 0.035 / max(radius, minor))))
    count = min(180, max(2, math.ceil(sweep / max(step, math.tau / 180))))
    points = [first]
    for i in range(1, count):
        phase = start + direction * sweep * i / count
        x, y = radius * math.cos(phase), minor * math.sin(phase)
        points.append([o + x * u + y * v for o, u, v in zip(center, axis_x, axis_y)])
    points.append(last)
    return points


def build(model):
    """Return serializable 3D edge paths and their incident STEP faces."""
    edges = []
    missing = 0
    point_count = 0
    for edge, faces in sorted(model.edge_faces.items()):
        try:
            points = edge_points(model, edge)
        except (ValueError, KeyError, TypeError, IndexError, OverflowError):
            points = None
        if (not points or point_count + len(points) > POINT_BUDGET
                or not all(len(point) == 3 and all(map(math.isfinite, point)) for point in points)):
            missing += 1
            continue
        point_count += len(points)
        edges.append({'id': edge, 'faces': sorted(faces), 'xyz': [[round(n, 6) for n in p] for p in points]})
    if not edges:
        return None
    return {'edges': edges, 'bounds': envelope([point for edge in edges for point in edge['xyz']]), 'missing': missing}


def load(step_path):
    """Read an existing STEP path for reports that did not persist the 3D view."""
    try:
        return build(Step(Path(step_path)))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError):
        return None


STYLE = '''<style>
.part-3d{--p3-bg:var(--diagram-bg,#163831);--p3-ink:var(--diagram-ink,#f1f8f3);--p3-muted:var(--diagram-muted,#a9c2b9);--p3-accent:var(--diagram-accent,#8de3be);--p3-line:var(--diagram-line,#527269);color:var(--p3-ink);background:var(--p3-bg);border-radius:var(--radius-panel,16px);margin:0;min-width:0;padding:clamp(12px,3vw,23px);font-family:var(--sans,system-ui);font-variant-numeric:tabular-nums}
.part-3d p{margin:0}.part-3d .p3-caption{display:flex;justify-content:space-between;align-items:baseline;gap:8px;flex-wrap:wrap;font-size:13px;font-weight:650}
.part-3d .p3-help,.part-3d .p3-size{color:var(--p3-muted);font-size:12px;font-weight:500}
.part-3d .p3-canvas{display:block;width:100%;height:clamp(210px,41vw,440px);touch-action:none;cursor:grab}
.part-3d[data-shared-picker]{padding:clamp(12px,1.8vw,18px)}
.part-3d[data-shared-picker] .p3-canvas{height:var(--viewer-plot-height,clamp(180px,22vw,270px))}
.part-3d[data-shared-picker] .p3-controls{margin-top:12px}
.part-3d .p3-canvas:active{cursor:grabbing}
.part-3d :is(.p3-canvas,.p3-button,.p3-select):focus-visible{outline:2px solid var(--p3-accent);outline-offset:3px}
.part-3d .p3-controls{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:0 0 8px}
.part-3d .p3-button,.part-3d .p3-select{min-height:34px;padding:4px 9px;border:1px solid var(--p3-line);border-radius:var(--radius-control,8px);color:var(--p3-ink);background:var(--p3-bg);font:600 13px/1.2 var(--sans,system-ui)}
.part-3d .p3-button{cursor:pointer;user-select:none;-webkit-user-select:none}.part-3d .p3-button:hover{border-color:var(--p3-accent);color:var(--p3-accent)}
.part-3d .p3-select{max-width:100%}.part-3d .p3-status{color:var(--p3-accent);font-size:12px;line-height:1.45;overflow-wrap:anywhere}
</style>'''


SCRIPT = '''<script>
(() => {
    const root = document.currentScript.previousElementSibling;
    const canvas = root.querySelector('canvas');
    const drawing = canvas.getContext('2d');
    if (!drawing) return;
    const {edges, bounds, features} = JSON.parse(root.querySelector('script').textContent);
    const selector = root.querySelector('select');
    const sharedPicker = root.hasAttribute('data-shared-picker');
    const announcement = root.querySelector('.p3-status');
    const colors = getComputedStyle(root);
    const accent = colors.getPropertyValue('--p3-accent').trim();
    const muted = colors.getPropertyValue('--p3-muted').trim();
    const axisFont = `11px ${colors.fontFamily}`;
    const origin = bounds.map(([lo, hi]) => (lo + hi) / 2);
    const diameter = Math.hypot(...bounds.map(([lo, hi]) => hi - lo)) || 1;
    const offsetEdges = edges.map(({id, faces, xyz}) => ({id, faces, xyz:xyz.map(p => p.map((v, i) => v - origin[i]))}));
    const defaultYaw = -0.63, defaultPitch = 0.59;
    let yaw = defaultYaw, pitch = defaultPitch, zoom = 1, pointer = null;
    let selected = new Set(), frame = 0;

    function render() {
        frame = 0;
        const width = canvas.clientWidth, height = canvas.clientHeight;
        if (!width || !height) return;
        const dpi = Math.min(window.devicePixelRatio || 1, 2);
        if (canvas.width !== Math.round(width * dpi) || canvas.height !== Math.round(height * dpi)) {
            canvas.width = Math.round(width * dpi);
            canvas.height = Math.round(height * dpi);
        }
        drawing.setTransform(dpi, 0, 0, dpi, 0, 0);
        drawing.clearRect(0, 0, width, height);
        const scale = 0.9 * Math.min(width, height * 1.35) * zoom / diameter;
        const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
        function rotate([x, y, z]) {
            const planar = x * sy + y * cy;
            return [x * cy - y * sy, planar * cp + z * sp, z * cp - planar * sp];
        }
        const projected = offsetEdges.map(edge => {
            const path = edge.xyz.map(rotate);
            const emphasized = edge.faces.some(face => selected.has(face));
            return {path, emphasized, depth:path.reduce((sum, p) => sum + p[2], 0) / path.length};
        });
        projected.sort((a, b) => Number(a.emphasized) - Number(b.emphasized) || a.depth - b.depth);
        drawing.lineJoin = 'round';
        drawing.lineCap = 'round';
        for (const {path, emphasized, depth} of projected) {
            drawing.globalAlpha = emphasized ? 1 : (selected.size ? 0.30 : 0.48 + 0.40 * (depth / diameter + 0.5));
            drawing.strokeStyle = emphasized ? accent : muted;
            drawing.lineWidth = emphasized ? 2.2 : 1.25;
            drawing.beginPath();
            path.forEach(([x, y], i) => {
                const method = i ? 'lineTo' : 'moveTo';
                drawing[method](width / 2 + x * scale, height / 2 - y * scale);
            });
            drawing.stroke();
        }
        const axes = [['X', [1, 0, 0], '#f19a87'], ['Y', [0, 1, 0], accent], ['Z', [0, 0, 1], '#9cbefd']];
        drawing.globalAlpha = 1;
        drawing.lineWidth = 1.5;
        drawing.font = axisFont;
        for (const [label, basis, color] of axes) {
            const [dx, dy] = rotate(basis);
            const x = 33 + dx * 20, y = height - 33 - dy * 20;
            drawing.strokeStyle = drawing.fillStyle = color;
            drawing.beginPath();
            drawing.moveTo(33, height - 33);
            drawing.lineTo(x, y);
            drawing.stroke();
            if (Math.hypot(dx, dy) > 0.22) drawing.fillText(label, x + 3, y - 3);
        }
    }
    function schedule() {
        if (!frame) frame = requestAnimationFrame(render);
    }
    function adjustZoom(factor) {
        zoom = Math.max(0.55, Math.min(3.2, zoom * factor));
        schedule();
    }
    function orient(dx, dy) {
        yaw += dx;
        pitch += dy;
        schedule();
    }
    function reset() {
        yaw = defaultYaw;
        pitch = defaultPitch;
        zoom = 1;
        schedule();
    }
    function select(key) {
        const value = Object.hasOwn(features, key) ? features[key] : null;
        selected = new Set(value || []);
        if (selector) selector.value = value ? key : '';
        let label = '';
        if (value) {
            const faces = value.length <= 2 ? value.map(id => '#' + id).join(', ') : 'грани выделены';
            label = `${key} · ${faces}`;
        }
        else if (sharedPicker && key) label = `${key} · подсветка граней недоступна`;
        announcement.textContent = label;
        schedule();
    }
    canvas.addEventListener('pointerdown', event => {
        if (!event.isPrimary || event.button !== 0) return;
        pointer = {id:event.pointerId, x:event.clientX, y:event.clientY};
        canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener('pointermove', event => {
        if (!pointer || pointer.id !== event.pointerId) return;
        orient((event.clientX - pointer.x) * 0.010, (event.clientY - pointer.y) * 0.010);
        pointer.x = event.clientX;
        pointer.y = event.clientY;
    });
    canvas.addEventListener('lostpointercapture', () => {pointer = null;});
    canvas.addEventListener('wheel', event => {
        if (document.activeElement !== canvas) return;
        event.preventDefault();
        adjustZoom(event.deltaY > 0 ? 1 / 1.12 : 1.12);
    }, {passive:false});
    canvas.addEventListener('keydown', event => {
        const arrows = {ArrowLeft:[-0.11, 0], ArrowRight:[0.11, 0], ArrowUp:[0, -0.11], ArrowDown:[0, 0.11]};
        if (arrows[event.key]) orient(...arrows[event.key]);
        else if (event.key === '+' || event.key === '=') adjustZoom(1.13);
        else if (event.key === '-') adjustZoom(1 / 1.13);
        else if (event.key === 'Home') reset();
        else return;
        event.preventDefault();
    });
    root.querySelector('.p3-in').addEventListener('click', () => adjustZoom(1.25));
    root.querySelector('.p3-out').addEventListener('click', () => adjustZoom(1 / 1.25));
    root.querySelector('.p3-reset').addEventListener('click', reset);
    selector?.addEventListener('change', () => {
        if (selector.value) root.dispatchEvent(new CustomEvent('feature-picked', {bubbles:true, detail:selector.value}));
        else select('');
    });
    document.addEventListener('feature-picked', event => {
        if (typeof event.detail === 'string') select(event.detail);
    });
    if (!sharedPicker) {
        document.addEventListener('DOMContentLoaded', () => {
            const projection = document.querySelector('.part-diagram .pd-choice[aria-pressed="true"]');
            const thread = document.querySelector('.digital-thread .dt-element');
            select(projection?.dataset.pdElement ?? thread?.value ?? '');
        }, {once:true});
    }
    new ResizeObserver(schedule).observe(canvas);
    schedule();
})();
</script>'''


def render(data, features=None, *, shared_picker=False):
    """Provide an HTML fragment with embedded geometry and offline controls."""
    if not data or not data.get('edges'):
        return ''
    faces = {face for edge in data['edges'] for face in edge['faces']}
    linked = {str(key): ids for key, feature in (features or {}).items()
              if (ids := [face for face in feature.get('step_ids', []) if face in faces])}
    payload = json.dumps({**data, 'features': linked}, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    # JSON lives in an HTML raw-text element, so strings may not open a tag.
    payload = payload.replace('<', '\\u003c')
    picker = ''
    if linked and not shared_picker:
        options = ''.join(f'<option value="{escape(key, quote=True)}">{escape(key)}</option>' for key in linked)
        picker = f'<select class="p3-select" aria-label="Выделить элемент детали"><option value="">Вся деталь</option>{options}</select>'
    size = f"{len(data['edges'])} рёбер"
    if data['missing']:
        size = f"Пропущено рёбер · {data['missing']}" if shared_picker else f"{size} · пропущено {data['missing']} рёбер"
    metric = f'<span class="p3-size">{size}</span>' if not shared_picker or data['missing'] else ''
    help_text = 'Перетащите для вращения.' if shared_picker else 'Перетащите для вращения. Скрытые рёбра тоже показаны.'
    shared = ' data-shared-picker' if shared_picker else ''
    return f'''{STYLE}<figure class="part-3d"{shared}>
<figcaption class="p3-caption"><span>3D-каркас STEP</span>{metric}</figcaption>
<canvas class="p3-canvas" tabindex="0" aria-label="Интерактивный 3D-каркас. Стрелки вращают, плюс и минус меняют масштаб, Home сбрасывает вид."></canvas>
<div class="p3-controls">
{picker}
<button type="button" class="p3-button p3-in" aria-label="Увеличить масштаб">+</button>
<button type="button" class="p3-button p3-out" aria-label="Уменьшить масштаб">−</button>
<button type="button" class="p3-button p3-reset">Сбросить вид</button>
<span class="p3-status" aria-live="polite"></span>
</div>
<p class="p3-help">{help_text}</p>
<noscript><p class="p3-help">Для вращения включите JavaScript.</p></noscript>
<script type="application/json">{payload}</script></figure>{SCRIPT}'''
