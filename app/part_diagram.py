"""Interactive top view of the faces selected for the STEP sketch."""

from html import escape
from math import isfinite


STYLE = """
<style>
.part-diagram{--pd-bg:var(--diagram-bg,#163831);--pd-accent:var(--diagram-accent,#8de3be);--pd-ink:var(--diagram-ink,#f1f8f3);--pd-muted:var(--diagram-muted,#a9c2b9);--pd-line:var(--diagram-line,#527269);color:var(--pd-ink);background:var(--pd-bg);border-radius:var(--radius-panel,16px);margin:0;min-width:0;overflow:hidden;padding:clamp(12px,3vw,23px);container:part-diagram / inline-size;font-family:var(--sans,system-ui);font-variant-numeric:tabular-nums}
.part-diagram :where(p,ul){margin:0}
.part-diagram .pd-caption{display:flex;justify-content:space-between;align-items:baseline;gap:8px;flex-wrap:wrap;font-size:13px;font-weight:650}
.part-diagram .pd-size{color:var(--pd-muted);font-size:12px;font-weight:500;white-space:nowrap}
.part-diagram .pd-body{display:grid;align-items:start;gap:12px}
.part-diagram .pd-drawing{display:block;width:100%;height:auto;max-height:360px;overflow:visible}
.part-diagram[data-shared-picker]{padding:clamp(12px,1.8vw,18px)}
.part-diagram[data-shared-picker] .pd-drawing{height:var(--viewer-plot-height,clamp(180px,22vw,270px));max-height:none}
.part-diagram[data-shared-picker] .pd-choices{margin-bottom:8px}
.part-diagram .pd-grid{fill:none;stroke:var(--pd-line);stroke-width:.4;opacity:.5}
.part-diagram .pd-plate{fill:var(--pd-line);fill-opacity:.19;stroke:var(--pd-muted);stroke-width:1}
.part-diagram .pd-rim{fill:var(--pd-bg);stroke:var(--pd-muted);stroke-width:1.2}
.part-diagram .pd-pocket{fill:var(--pd-line);fill-opacity:.35}
.part-diagram .pd-step{fill:none;stroke:var(--pd-muted);stroke-width:1.3}
.part-diagram .pd-hidden-edge{fill:none;stroke:var(--pd-muted);stroke-width:1.2;stroke-dasharray:3 2;pointer-events:stroke}
.part-diagram .pd-dimension{fill:none;stroke:var(--pd-line);stroke-width:1}
.part-diagram .pd-label{fill:var(--pd-muted);font-size:10px;font-weight:600}
.part-diagram .pd-feature{cursor:pointer}
.part-diagram .pd-hit{fill:transparent;stroke:none}
.part-diagram .pd-cross{fill:none;stroke:var(--pd-muted);stroke-width:.6;stroke-dasharray:3 2}
.part-diagram .pd-feature:is(:hover,.pd-selected) :is(.pd-rim,.pd-cross,.pd-step,.pd-hidden-edge){stroke:var(--pd-accent)}
.part-diagram .pd-feature:is(:hover,.pd-selected) .pd-label{fill:var(--pd-accent)}
.part-diagram .pd-selected :is(.pd-rim,.pd-step,.pd-hidden-edge){stroke-width:2}
.part-diagram .pd-selected .pd-pocket{fill:var(--pd-accent);fill-opacity:.13}
.part-diagram .pd-choices{display:flex;flex-wrap:wrap;gap:5px;margin:0 0 12px}
.part-diagram .pd-choice{display:inline-flex;align-items:center;justify-content:center;min-height:34px;padding:4px 9px;border:1px solid var(--pd-line);border-radius:var(--radius-control,8px);color:var(--pd-ink);background:transparent;font:600 13px/1.2 var(--sans,system-ui);cursor:pointer}
.part-diagram .pd-choice:hover,.part-diagram .pd-choice[aria-pressed="true"]{border-color:var(--pd-accent);color:var(--pd-accent)}
.part-diagram .pd-choice:focus-visible{outline:2px solid var(--pd-accent);outline-offset:3px}
.part-diagram .pd-detail{padding-top:10px;border-top:1px solid var(--pd-line);min-width:0}
.part-diagram .pd-detail[hidden]{display:none}
.part-diagram .pd-detail p{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 8px;align-items:baseline;color:var(--pd-accent);font-size:13px;font-weight:650}
.part-diagram .pd-op,.part-diagram .pd-step-ids{color:var(--pd-muted);font-size:11px;line-height:1.45}
.part-diagram .pd-detail ul{list-style:none;padding:0}
.part-diagram .pd-detail .pd-values{display:flex;flex-wrap:wrap;gap:4px;padding-top:6px}
.part-diagram .pd-values li{padding:3px 6px;border-radius:4px;background:color-mix(in srgb,var(--pd-line) 31%,transparent);font-size:11px;line-height:1.35}
.part-diagram .pd-step-ids{display:block;padding:6px 0;overflow-wrap:anywhere}
.part-diagram .pd-detail .pd-limits-label{display:flex;justify-content:space-between;gap:8px;padding:5px 0 1px;border-top:1px solid var(--pd-line);color:var(--pd-muted);font-size:10px;line-height:1.35}
.part-diagram .pd-limits li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:5px;padding:4px 0;font-size:12px;line-height:1.27}
.part-diagram .pd-limits li+li{border-top:1px solid color-mix(in srgb,var(--pd-line) 47%,transparent)}
.part-diagram .pd-limits small{display:block;color:var(--pd-muted);font-size:10px;line-height:1.4}
.part-diagram .pd-limits strong{font-size:11px;font-weight:650;line-height:1.3;text-align:right}
.part-diagram .pd-detail .pd-legacy-dims{font-size:12px;line-height:1.6;padding-top:6px}
.part-diagram .pd-measurements,.part-diagram .pd-unmapped{color:var(--pd-muted);font-size:12px;line-height:1.45}
.part-diagram .pd-measurements{display:flex;flex-wrap:wrap;gap:3px 10px;font-size:13px;color:var(--pd-ink)}
.part-diagram .pd-measurements li+li{border-inline-start:1px solid var(--pd-line);padding-inline-start:10px}
.part-diagram .pd-unmapped{border-top:1px solid var(--pd-line);padding-top:10px;overflow-wrap:anywhere}
@container part-diagram (min-width:660px){.part-diagram:not([data-shared-picker]) .pd-body{grid-template-columns:minmax(0,1.65fr) minmax(260px,1fr);align-items:center;gap:24px}}
</style>
"""

SCRIPT = """
<script>
(() => {
    const diagram = document.currentScript.previousElementSibling;
    const choices = [...diagram.querySelectorAll('.pd-choice')];
    const drawing = [...diagram.querySelectorAll('.pd-feature')];
    const details = [...diagram.querySelectorAll('.pd-detail')];
    const unmapped = diagram.querySelector('.pd-unmapped');
    const sharedPicker = diagram.hasAttribute('data-shared-picker');
    function select(element) {
        const feature = choices.find(button => button.dataset.pdElement === element)?.dataset.pdKey;
        choices.forEach(button => button.setAttribute('aria-pressed', button.dataset.pdKey === feature));
        drawing.forEach(mark => mark.classList.toggle('pd-selected', mark.dataset.pdKey === feature));
        details.forEach(panel => panel.hidden = panel.dataset.pdKey !== feature);
        if (unmapped) {
            unmapped.hidden = !element || feature !== undefined;
            unmapped.textContent = unmapped.hidden ? '' : `${element} · элемент не показан на виде сверху`;
        }
    }
    function publish(element) {
        diagram.dispatchEvent(new CustomEvent('feature-picked', { bubbles: true, detail: element }));
    }
    diagram.addEventListener('click', event => {
        const target = event.target.closest('.pd-choice, .pd-feature');
        if (target) {
            publish(target.dataset.pdElement);
        }
    });
    document.addEventListener('feature-picked', event => {
        if (typeof event.detail === 'string') select(event.detail);
    });
    if (!sharedPicker) {
        document.addEventListener('DOMContentLoaded', () => {
            const active = choices.find(button => button.getAttribute('aria-pressed') === 'true');
            if (active) publish(active.dataset.pdElement);
        }, {once:true});
    }
})();
</script>
"""


def value(number):
    return f"{number:g}".replace(".", ",")


def coord(number):
    return f"{number:.3f}".rstrip("0").rstrip(".")


def line(x1, y1, x2, y2, css):
    return (f'<line x1="{coord(x1)}" y1="{coord(y1)}" '
            f'x2="{coord(x2)}" y2="{coord(y2)}" class="{css}"/>')


def caption(x, y, text, anchor="middle"):
    return (f'<text x="{coord(x)}" y="{coord(y)}" '
            f'text-anchor="{anchor}" class="pd-label">{escape(text)}</text>')


def rect(x, y, width, height, css, radius=None):
    rounded = f' rx="{coord(radius)}"' if radius is not None else ""
    return (f'<rect x="{coord(x)}" y="{coord(y)}" width="{coord(width)}" '
            f'height="{coord(height)}"{rounded} class="{css}"/>')


def circle(x, y, radius, css):
    return f'<circle cx="{coord(x)}" cy="{coord(y)}" r="{coord(radius)}" class="{css}"/>'


def references(left, top, right, bottom, width, height):
    h = bottom + 21
    w = left - 32
    marks = [
        line(left, bottom + 5, left, h + 4, "pd-dimension"),
        line(right, bottom + 5, right, h + 4, "pd-dimension"),
        line(left, h, right, h, "pd-dimension"),
        line(w + 4, top, left - 5, top, "pd-dimension"),
        line(w + 4, bottom, left - 5, bottom, "pd-dimension"),
        line(w + 8, top, w + 8, bottom, "pd-dimension"),
        caption((left + right) / 2, h + 13, f"{value(width)} мм · X"),
        caption(w - 3, (top + bottom) / 2, value(height)),
        caption(w - 3, (top + bottom) / 2 + 13, "мм · Y"),
    ]
    return "".join(marks)


def hole_dimensions(hole):
    return [f"Ø {value(hole['diameter'])} мм", f"X {value(hole['x'])} мм", f"Y {value(hole['y'])} мм"]


def part_features(sketch, x, y, scale, top, bottom):
    target = (sketch.get("target") or {}).get("id")
    transition = sketch.get("transition")
    features = []
    for hole in sketch["holes"]:
        hx = x(hole["x"])
        hy = y(hole["y"])
        radius = hole["diameter"] * scale / 2
        mark = radius + 5
        drawing = (
            line(hx - mark, hy, hx + mark, hy, "pd-cross")
            + line(hx, hy - mark, hx, hy + mark, "pd-cross")
            + circle(hx, hy, radius, "pd-rim")
            + circle(hx, hy, max(radius + 4, 12), "pd-hit")
            + caption(hx, hy - mark - 2, hole["id"])
        )
        selected = hole["id"] == target
        name = f"Отверстие {hole['id']}"
        features.append((hole["id"], hole["id"], name, drawing, hole_dimensions(hole), transition if selected else None, selected))
    for bore in sketch.get("counterbores", []):
        identifier = bore["id"]
        hx = x(bore["x"])
        hy = y(bore["y"])
        radius = bore["diameter"] * scale / 2
        drawing = circle(hx, hy, radius, "pd-hidden-edge") + caption(hx, hy + radius + 9, identifier)
        features.append((identifier, identifier, "Нижняя ступень", drawing, hole_dimensions(bore), None, False))
    for pocket in sketch["pockets"]:
        if isinstance(pocket, dict):
            identifier = pocket["id"]
            xmin, ymin, xmax, ymax = pocket["rectangle"]
            radius = pocket["radius"]
        else:
            identifier = "P01"
            xmin, ymin, xmax, ymax, radius = pocket
        width, height = xmax - xmin, ymax - ymin
        drawing = rect(x(xmin), y(ymax), width * scale, height * scale, "pd-rim pd-pocket", radius * scale)
        drawing += caption(x((xmin + xmax) / 2), y((ymin + ymax) / 2) + 3, identifier)
        details = [f"X {value(width)} мм × Y {value(height)} мм", f"Скругления R{value(radius)} мм"]
        features.append((identifier, "Карман", "Верхний карман", drawing, details, None, False))
    for step in sketch["step_lines"]:
        identifier, location = (step["id"], step["x"]) if isinstance(step, dict) else ("S01", step)
        sx = x(location)
        drawing = line(sx, top, sx, bottom, "pd-step") + rect(sx - 4, top, 8, bottom - top, "pd-hit")
        drawing += caption(sx - 3, top - 4, identifier, anchor="end")
        features.append((identifier, "Уступ", "Линия уступа", drawing, [f"X {value(location)} мм"], None, False))
    return features


def requirement_line(row):
    sources = " · ".join(part for part in (row["id"], row["instrument"]) if part)
    bases = f'<small>Базы {escape(row["bases"])}</small>' if row["bases"] else ""
    return (f'<li><span>{escape(row["label"])}<small>{escape(sources)}</small></span>'
            f'<strong>{escape(row["limit"])}{bases}</strong></li>')


def feature_evidence(identifier, evidence, title, dimensions, transition):
    if not evidence:
        listing = "".join(f"<li>{escape(text)}</li>" for text in dimensions)
        note = f'{escape(transition)} · A02' if transition else "STEP"
        return f'<p>{escape(title)}<span class="pd-op">{note}</span></p><ul class="pd-legacy-dims">{listing}</ul>'
    operation = evidence["operation"]
    op = ""
    if operation:
        workplace = operation["machine"] or operation["status_text"]
        op = f'{operation["number"]} / {operation["code"]} · {workplace}'
        if operation["machine"] and operation["status_text"] != "Назначено":
            op += f' · {operation["status_text"]}'
    found = "".join(f"<li>{escape(text)}</li>" for text in evidence["measurements"])
    ids = ", ".join(f"#{identity}" for identity in evidence["step_ids"])
    facts = "".join(requirement_line(row) for row in evidence["requirements"])
    return (f'<p>{escape(identifier)} · {escape(evidence["title"])}<span class="pd-op">{escape(op)}</span></p>'
            f'<ul class="pd-values" aria-label="Геометрия STEP">{found}</ul>'
            f'<span class="pd-step-ids">Грани STEP {escape(ids)}</span>'
            '<div class="pd-limits-label" aria-hidden="true"><span>Требования A02</span><span>Пределы годности</span></div>'
            f'<ul class="pd-limits" aria-label="Требования A02 и средства контроля">{facts}</ul>')


def render(result, *, shared_picker=False):
    """Return a self-contained HTML figure, or no figure when the sketch is unavailable."""
    sketch = result.get("diagram_data") or result.get("sketch_data")
    if not sketch:
        return ""
    xmin, ymin, xmax, ymax = sketch["rectangle"]
    width, height = xmax - xmin, ymax - ymin
    if min(width, height) <= 0 or not all(isfinite(v) for v in (width, height)):
        return ""
    scale = min(296 / width, 164 / height)
    left = 73 + (296 - width * scale) / 2
    top = 23 + (164 - height * scale) / 2
    right, bottom = left + width * scale, top + height * scale

    def x(v):
        return left + (v - xmin) * scale

    def y(v):
        return top + (ymax - v) * scale

    features = part_features(sketch, x, y, scale, top, bottom)
    if not features:
        return ""
    selected_exists = any(item[-1] for item in features)
    marks, choices, panels = [], [], []
    for key, (element_id, label, title, drawing, dimensions, transition, selected) in enumerate(features):
        active = selected or (not selected_exists and key == 0)
        pressed = "true" if active else "false"
        marks.append(
            f'<g class="pd-feature{" pd-selected" if active else ""}" data-pd-key="{key}" data-pd-element="{escape(element_id)}">'
            f'<title>{escape(label)}</title>{drawing}</g>'
        )
        choices.append(
            f'<button type="button" class="pd-choice" data-pd-key="{key}" data-pd-element="{escape(element_id)}" aria-pressed="{pressed}">'
            f'{escape(label)}</button>'
        )
        source = sketch.get("elements", {}).get(element_id)
        if shared_picker:
            measured = (source or {}).get("measurements") or dimensions
            facts = "".join(f"<li>{escape(text)}</li>" for text in measured)
            evidence = f'<ul class="pd-measurements" aria-label="Размеры элемента по STEP">{facts}</ul>'
        else:
            labeled = (sketch.get("dimensions") or dimensions) if selected else dimensions
            evidence = feature_evidence(element_id, source, title, labeled, transition)
        panels.append(f'<div class="pd-detail" data-pd-key="{key}"{"" if active else " hidden"}>{evidence}</div>')
    horizontal_grid = "".join(line(0, v, 404, v, "pd-grid") for v in range(0, 226, 12))
    vertical_grid = "".join(line(v, 0, v, 226, "pd-grid") for v in range(0, 404, 12))
    plate = rect(left, top, width * scale, height * scale, "pd-plate")
    dimensions = result.get("dimensions") or (width, height)
    extent = " × ".join(value(v) for v in dimensions)
    part = escape(result["job"]["part_id"])
    target = (sketch.get("target") or {}).get("id")
    desc = f"Точное отверстие {escape(target)}." if target else ""
    if sketch.get("counterbores"):
        desc += " Скрытые кромки нижней ступени показаны штриховой линией."
    unmapped = '<p class="pd-unmapped" hidden></p>' if shared_picker else ''
    inspection = f'<div aria-live="polite" aria-atomic="true">{"".join(panels)}{unmapped}</div>'
    linked = ' data-shared-picker' if shared_picker else ''
    return (
        f'{STYLE}<figure class="part-diagram"{linked}>'
        f'<figcaption class="pd-caption">Вид сверху по STEP<span class="pd-size">{extent} мм</span></figcaption>'
        '<div class="pd-body">'
        '<svg class="pd-drawing" viewBox="0 0 404 226" role="img" aria-labelledby="pd-title pd-description">'
        f'<title id="pd-title">{part}, проекция XY</title>'
        f'<desc id="pd-description">Контур детали и выбранные элементы STEP. {desc}</desc>'
        f'{horizontal_grid}{vertical_grid}{plate}{references(left, top, right, bottom, width, height)}'
        f'{"".join(marks)}</svg>'
        f'<div><div class="pd-choices" role="group" aria-label="Элементы STEP">{"".join(choices)}</div>'
        f'{inspection}</div></div></figure>{SCRIPT}'
    )
