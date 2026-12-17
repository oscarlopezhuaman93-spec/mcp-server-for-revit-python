# -*- coding: UTF-8 -*-
"""
Views of the Acero window besides the plan sketch: the column elevation
(stirrup zones in color, like a detail drawing) and a 3D view with Revit-
like detail levels. Plus the zoom/pan helper shared by the 2D views.

WPF drawing only (no Revit API): the window hands in plain data - meters,
local section coordinates, z measured up from the column base.

Runs inside Revit's IronPython engine - no f-strings.
"""
import math

from System.Windows import FontWeights, Point, Size
from System.Windows.Controls import Canvas, TextBlock
from System.Windows.Media import Color, Colors, DoubleCollection, PointCollection, RotateTransform, SolidColorBrush
from System.Windows.Media.Media3D import (
    AmbientLight,
    DiffuseMaterial,
    DirectionalLight,
    GeometryModel3D,
    MaterialGroup,
    MeshGeometry3D,
    Model3DGroup,
    ModelVisual3D,
    PerspectiveCamera,
    Point3D,
    SpecularMaterial,
    Vector3D,
)
from System.Windows.Shapes import Line, Polygon, Rectangle

DETAIL_LEVELS = (u"Bajo", u"Medio", u"Alto")


def _brush(r, g, b, a=255):
    return SolidColorBrush(Color.FromArgb(a, r, g, b))


def _color(r, g, b, a=255):
    return Color.FromArgb(a, r, g, b)


# Zone colors (Z1, Z2, Z3...) like a stirrup detail drawing.
ZONE_BRUSHES = [
    _brush(232, 90, 160), _brush(70, 190, 120), _brush(185, 90, 220),
    _brush(240, 160, 50), _brush(70, 150, 230),
]
C_EDGE = _brush(214, 120, 60)
C_CONF = _brush(40, 150, 90)
C_BAR = _brush(40, 40, 40)
C_CONCRETE = _brush(225, 228, 232)
C_JOINT = _brush(200, 204, 210)
C_NEIGHBOR = _brush(236, 238, 241)
C_NEIGHBOR_EDGE = _brush(150, 155, 162)
C_NEIGHBOR_TEXT = _brush(90, 95, 105)
C_TEXT = _brush(40, 40, 40)
C_DIM = _brush(40, 110, 220)
C_LAP = _brush(220, 60, 60, 70)  # lap splice zone, see-through
C_LAP_TEXT = _brush(190, 40, 40)


# --- zoom / pan for the 2D canvases ------------------------------------------

class Nav2D(object):
    """Zoom and pan of a 2D view. `frame` is (scale, ox, oy) - pixel =
    (ox + x * scale, oy - y * scale) - or None to fit the drawing."""

    def __init__(self):
        self.frame = None
        self._drag = None

    def reset(self):
        self.frame = None
        self._drag = None

    def resolve(self, fitted):
        return self.frame or fitted

    def wheel(self, fitted, point, delta):
        """Zoom by the wheel, keeping the point under the cursor fixed."""
        scale, ox, oy = self.resolve(fitted)
        factor = 1.2 if delta > 0 else 1 / 1.2
        wx, wy = (point.X - ox) / scale, (oy - point.Y) / scale
        new_scale = scale * factor
        self.frame = (new_scale, point.X - wx * new_scale, point.Y + wy * new_scale)

    def start_pan(self, fitted, point):
        self._drag = (point, self.resolve(fitted))

    def pan(self, point):
        """True while a pan is going on (the frame moved)."""
        if self._drag is None:
            return False
        start, (scale, ox, oy) = self._drag
        self.frame = (scale, ox + point.X - start.X, oy + point.Y - start.Y)
        return True

    def end_pan(self):
        self._drag = None


def fit_frame(width, height, x0, y0, x1, y1, margins=(30, 30, 30, 30)):
    """(scale, ox, oy) fitting box (x0..x1, y0..y1) into a width x height
    canvas; margins = left, top, right, bottom in pixels."""
    left, top, right, bottom = margins
    span_x = max(x1 - x0, 1e-6)
    span_y = max(y1 - y0, 1e-6)
    scale = min((width - left - right) / span_x, (height - top - bottom) / span_y)
    cx = left + (width - left - right) / 2.0
    cy = top + (height - top - bottom) / 2.0
    return scale, cx - (x0 + x1) / 2.0 * scale, cy + (y0 + y1) / 2.0 * scale


# --- elevation ----------------------------------------------------------------

def _px(frame, x, y):
    scale, ox, oy = frame
    return ox + x * scale, oy - y * scale


def _line(canvas, frame, a, b, brush, thickness, dash=False):
    x1, y1 = _px(frame, a[0], a[1])
    x2, y2 = _px(frame, b[0], b[1])
    line = Line()
    line.X1, line.Y1, line.X2, line.Y2 = x1, y1, x2, y2
    line.Stroke = brush
    line.StrokeThickness = thickness
    if dash:
        dashes = DoubleCollection()
        dashes.Add(4)
        dashes.Add(2)
        line.StrokeDashArray = dashes
    line.IsHitTestVisible = False
    canvas.Children.Add(line)


def _polygon(canvas, frame, points, fill, stroke=None):
    shape = Polygon()
    pts = PointCollection()
    for x, y in points:
        px, py = _px(frame, x, y)
        pts.Add(Point(px, py))
    shape.Points = pts
    shape.Fill = fill
    if stroke is not None:
        shape.Stroke = stroke
        shape.StrokeThickness = 1
    shape.IsHitTestVisible = False
    canvas.Children.Add(shape)


def _rect(canvas, frame, x0, y0, x1, y1, fill, stroke=None):
    left, top = _px(frame, x0, y1)
    right, bottom = _px(frame, x1, y0)
    rect = Rectangle()
    rect.Width = max(right - left, 0.5)
    rect.Height = max(bottom - top, 0.5)
    rect.Fill = fill
    if stroke is not None:
        rect.Stroke = stroke
        rect.StrokeThickness = 1
    rect.IsHitTestVisible = False
    Canvas.SetLeft(rect, left)
    Canvas.SetTop(rect, top)
    canvas.Children.Add(rect)


def _text(canvas, frame, x, y, text, brush=C_TEXT, size=11, anchor="center", bold=False):
    tb = TextBlock()
    tb.Text = text
    tb.FontSize = size
    tb.Foreground = brush
    if bold:
        tb.FontWeight = FontWeights.Bold
    tb.IsHitTestVisible = False
    tb.Measure(Size(1e4, 1e4))
    px, py = _px(frame, x, y)
    w, h = tb.DesiredSize.Width, tb.DesiredSize.Height
    left = {"center": px - w / 2.0, "left": px, "right": px - w}[anchor]
    Canvas.SetLeft(tb, left)
    Canvas.SetTop(tb, py - h / 2.0)
    canvas.Children.Add(tb)


def _zone_runs(tagged):
    """[(zone, first_offset, last_offset, count)] of consecutive stirrups
    in the same zone."""
    runs = []
    for offset, zone in tagged:
        if runs and runs[-1][0] == zone:
            z, first, _, count = runs[-1]
            runs[-1] = (z, first, offset, count + 1)
        else:
            runs.append((zone, offset, offset, 1))
    return runs


def _zone_label(family, zone):
    if zone < len(family["zones"]):
        count, spacing = family["zones"][zone]
        return u"{}@{:.2f}".format(count, spacing)
    return u"rto@{:.2f}".format(family["rest"])


def _widen(data):
    """Horizontal exaggeration of the elevation: a 0.30 x 3.45 m column at
    true scale is a thin strip, so its width is drawn up to 4 times wider
    (heights stay true)."""
    return max(1.0, min(4.0, data["height"] / (data["width"] * 4.0)))


def _vtext(canvas, frame, x, y, text, brush, size=10):
    """Text turned 90 degrees (reading upwards) just left of the vertical
    line at x, centred on y - how a vertical dimension is written."""
    tb = TextBlock()
    tb.Text = text
    tb.FontSize = size
    tb.Foreground = brush
    tb.IsHitTestVisible = False
    tb.Measure(Size(1e4, 1e4))
    w, h = tb.DesiredSize.Width, tb.DesiredSize.Height
    px, py = _px(frame, x, y)
    tb.RenderTransformOrigin = Point(0.5, 0.5)
    tb.RenderTransform = RotateTransform(-90)
    cx = px - 3 - h / 2.0  # the turned text is h wide
    Canvas.SetLeft(tb, cx - w / 2.0)
    Canvas.SetTop(tb, py - h / 2.0)
    canvas.Children.Add(tb)
    return w  # its length along the line, in pixels


def _elevation_unit(data):
    """Spacing unit (m) of the elevation's annotations: 1/25 of the drawing
    height, so dimensions and texts keep the same room at any size."""
    zs = [0.0, data["height"]]
    zs += [z for n in data.get("neighbors", []) for z in (n["box"][2], n["box"][5])]
    return max(max(zs) - min(zs), 1.0) / 25.0


def _dimension_layout(data):
    """(edge, x_chain, x_total): the left edge of the drawing (the slab,
    beam or footing reaching furthest, or the zone bands), and the x of
    the dimension chain and of the total height, well clear of it."""
    widen = _widen(data)
    half = data["width"] * widen / 2.0
    u = _elevation_unit(data)
    edge = min([s["x"] * widen - half - 0.17 for s in _segments(data)]
               + [n["box"][0] * widen for n in data.get("neighbors", [])])
    x_chain = edge - 1.6 * u
    return edge, x_chain, x_chain - 2.6 * u


def _segments(data):
    """The columns of the drawing, bottom up: several picked columns of one
    type stacked ("segments": x/y offset and base z from the lowest one, m),
    or the one column. Each: x, y, z, height, clear, edge, conf, joint."""
    return data.get("segments") or [{
        "x": 0.0, "y": 0.0, "z": 0.0, "height": data["height"],
        "clear": data.get("clear", data["height"]), "edge": data.get("edge"),
        "conf": data.get("conf"), "joint": data.get("joint", []), "joint_conf": data.get("joint_conf", []),
    }]


def _dimension(canvas, frame, x, z0, z1, text, x_from, u, place=0):
    """A vertical dimension at x from z0 to z1: extension lines from
    x_from, the dimension line with ticks and its value written along it.
    A value that doesn't fit between the ticks goes past the end: place
    -1 below z0, +1 above z1 (0 keeps it in the middle)."""
    t = 0.25 * u
    for z in (z0, z1):
        _line(canvas, frame, (x_from, z), (x - t, z), C_DIM, 0.8)
        _line(canvas, frame, (x - t * 0.7, z - t * 0.7), (x + t * 0.7, z + t * 0.7), C_DIM, 1.2)
    _line(canvas, frame, (x, z0), (x, z1), C_DIM, 1)
    scale = frame[0]
    probe = TextBlock()
    probe.Text = text
    probe.FontSize = 10
    probe.Measure(Size(1e4, 1e4))
    length = probe.DesiredSize.Width / scale  # meters along the line
    if length + 0.3 * u < z1 - z0:
        z = (z0 + z1) / 2.0
    elif place == 0:
        # too short in the middle of the chain: beside it, further out
        _vtext(canvas, frame, x - 0.9 * u, (z0 + z1) / 2.0, text, C_DIM)
        return
    elif place > 0:
        z = z1 + 0.2 * u + length / 2.0
        _line(canvas, frame, (x, z1), (x, z1 + 0.2 * u + length), C_DIM, 0.8)
    else:
        z = z0 - 0.2 * u - length / 2.0
        _line(canvas, frame, (x, z0), (x, z0 - 0.2 * u - length), C_DIM, 0.8)
    _vtext(canvas, frame, x, z, text, C_DIM)


def _dimensions(canvas, frame, data):
    """Dimensions on the left of the elevation, past the slab/footing: a
    chain through footing, clear height and the beam/slab over it (of each
    stacked column), plus the total height further out."""
    height = data["height"]
    neighbors = data.get("neighbors", [])
    marks = [0.0, height]
    for s in _segments(data):
        marks += [s["z"], s["z"] + s["clear"], s["z"] + s["height"]]
    footings = [n["box"][2] for n in neighbors if n["label"] == u"ZAPATA"]
    if footings and min(footings) < -0.01:
        marks.append(min(footings))
    framing = [n["box"][5] for n in neighbors if n["label"] in (u"VIGA", u"LOSA")]
    if framing and max(framing) > height + 0.01:
        marks.append(max(framing))
    levels = []
    for z in sorted(marks):
        if not levels or z - levels[-1] > 0.01:
            levels.append(z)
    u = _elevation_unit(data)
    edge, x_chain, x_total = _dimension_layout(data)
    x_from = edge - 0.3 * u  # extension lines start a little off the drawing
    spans = list(zip(levels, levels[1:]))
    for i, (z0, z1) in enumerate(spans):
        # a short span at the top writes its value above the chain; the
        # others beside it (below would run into the texts at the bottom)
        place = 1 if i == len(spans) - 1 and i > 0 else 0
        _dimension(canvas, frame, x_chain, z0, z1, u"{:.2f}".format(z1 - z0), x_from, u, place)
    _dimension(canvas, frame, x_total, 0.0, height, u"H = {:.2f}".format(height), x_chain, u)


def _floor(data):
    return min([0.0] + [n["box"][2] for n in data.get("neighbors", [])])


def elevation_extent(data):
    u = _elevation_unit(data)
    widen = _widen(data)
    half = data["width"] * widen / 2.0
    neighbors = data.get("neighbors", [])
    zs = [z for n in neighbors for z in (n["box"][2], n["box"][5])]
    right = max([s["x"] * widen + half + 0.90 for s in _segments(data)]  # room for the editable cotas
                + [n["box"][3] * widen for n in neighbors])
    top = max([data["height"]] + zs) + 1.2 * u
    bottom = _floor(data) - 2.8 * u  # "Luz libre" and the message
    _, _, x_total = _dimension_layout(data)
    return x_total - 1.2 * u, bottom, right, top


C_IZAJE = _brush(142, 68, 173)
C_EDIT = _brush(255, 243, 176)


def _edit_text(canvas, frame, x, y, text, tag):
    """A value the user edits with a click (Tag = what it edits)."""
    from System.Windows.Input import Cursors
    tb = TextBlock()
    tb.Text = text + u"  \u270e"
    tb.FontSize = 10
    tb.FontWeight = FontWeights.Bold
    tb.Foreground = C_DIM
    tb.Background = C_EDIT
    tb.Tag = tag
    tb.Cursor = Cursors.Hand
    tb.ToolTip = u"Clic para editar"
    tb.Measure(Size(1e4, 1e4))
    px, py = _px(frame, x, y)
    Canvas.SetLeft(tb, px)
    Canvas.SetTop(tb, py - tb.DesiredSize.Height / 2.0)
    canvas.Children.Add(tb)


def _foundation_ends(canvas, frame, data, segments, widen, half):
    """Izaje stirrups over the footing with their editable height, the
    bars run down into the foundation (editable anchorage) with their
    bottom legs, and the top legs where the bars end."""
    s = segments[0]
    cx, base = s["x"] * widen, s["z"]
    u = _elevation_unit(data)
    horiz = s.get("horiz")
    if horiz:
        # a wall's horizontal bars, run into the columns at its ends
        al, ar = horiz["al"], horiz["ar"]
        for z in horiz["levels"]:
            _line(canvas, frame, (cx - half - al, base + z), (cx + half + ar, base + z), C_EDGE, 1.5)
        ztop = base + max(horiz["levels"] or [0.0])
        _edit_text(canvas, frame, cx - half - al - 0.05, ztop + 0.12, u"Anclaje izq {:.2f} m".format(max(0.0, al)), "anc_l")
        _edit_text(canvas, frame, cx + half + 0.02, ztop + 0.12, u"Anclaje der {:.2f} m".format(max(0.0, ar)), "anc_r")
    mesh_v = s.get("mesh_v")
    if mesh_v:
        # a wall's mesh: its vertical bars, run down into the element under it
        anchor = mesh_v.get("anchor") or 0.0
        top = base + s["height"] - 0.04
        for x in mesh_v["xs"]:
            _line(canvas, frame, (cx + x * widen, base - anchor), (cx + x * widen, top), C_BAR, 1.5)
        if anchor:
            x = cx - half - 0.10
            _line(canvas, frame, (x, base), (x, base - anchor), C_DIM, 1)
            for z in (base, base - anchor):
                _line(canvas, frame, (x - 0.03, z), (x + 0.03, z), C_DIM, 1)
            _text(canvas, frame, x - 0.04, base - anchor / 2.0, u"Anclaje {:.2f} m".format(anchor),
                  brush=C_DIM, size=10, anchor="right", bold=True)
    for offset in s.get("izaje", []):
        _line(canvas, frame, (cx - half + 0.01, base + offset), (cx + half - 0.01, base + offset), C_IZAJE, 2)
    if s.get("izaje_h"):
        h = s["izaje_h"]
        x = cx + half + 0.12
        _line(canvas, frame, (cx + half, base + h), (x + 0.05, base + h), C_IZAJE, 1)
        _line(canvas, frame, (x, base), (x, base + h), C_IZAJE, 1)
        _edit_text(canvas, frame, x + 0.04, base + h * 0.3, u"Izaje {:.2f} m".format(h), "izaje_h")
    anchor = s.get("anchor")
    if anchor is not None:
        leg, out = s.get("leg_bot", 0.0), s.get("dir_bot") != u"Adentro"
        for bx in data["bars_x"]:
            x = cx + bx * widen
            _line(canvas, frame, (x, base), (x, base - anchor), C_BAR, 2)
            if leg:
                sign = (1.0 if bx >= 0 else -1.0) * (1.0 if out else -1.0)
                _line(canvas, frame, (x, base - anchor), (x + sign * leg, base - anchor), C_BAR, 2)
        _edit_text(canvas, frame, cx + half + 0.12, base - anchor / 2.0, u"Anclaje {:.2f} m".format(anchor), "anchor")
    top_seg = segments[-1]
    if top_seg.get("leg_top"):
        leg, out = top_seg["leg_top"], top_seg.get("dir_top") == u"Afuera"
        z = top_seg["z"] + top_seg["height"] - 0.05
        tcx = top_seg["x"] * widen
        for bx in data["bars_x"]:
            x = tcx + bx * widen
            sign = (1.0 if bx >= 0 else -1.0) * (1.0 if out else -1.0)
            _line(canvas, frame, (x, z), (x + sign * leg, z), C_BAR, 2)


def draw_elevation(canvas, data, frame):
    """Column elevation: concrete, beam/joint at the top, longitudinal bars,
    stirrups at their real heights, and the stirrup zones of the edge
    distribution as colored bands (Z1, Z2...) with their spacing.

    `data`: width, height, clear (m, from the base), bars_x [x...], edge /
    conf families {"zones", "rest", "tagged": [(offset, zone)]} or None,
    joint [offsets above the clear height], message (text or None); or,
    for several stacked columns, "segments" with those per column (see
    `_segments`) and height the total."""
    canvas.Children.Clear()
    if data is None:
        return
    widen = _widen(data)
    half = data["width"] * widen / 2.0
    neighbors = data.get("neighbors", [])
    segments = _segments(data)
    # The elements touching the columns, behind them (x widened like the
    # column), each with its name; the columns are drawn over them.
    for n in neighbors:
        x0, _, z0, x1, _, z1 = n["box"]
        _rect(canvas, frame, x0 * widen, z0, x1 * widen, z1, C_NEIGHBOR, C_NEIGHBOR_EDGE)
    for s in segments:
        cx, base = s["x"] * widen, s["z"]
        clear, top = base + s["clear"], base + s["height"]
        _rect(canvas, frame, cx - half, base, cx + half, clear, C_CONCRETE, C_BAR)
        if top - clear > 1e-3:
            _rect(canvas, frame, cx - half, clear, cx + half, top, C_JOINT, C_BAR)
            if not neighbors:
                _text(canvas, frame, cx, top + 0.06, u"VIGA / NUDO", bold=True)
    # one name per kind (VIGA, LOSA, ZAPATA) and column, on its biggest piece
    biggest = {}
    for n in neighbors:
        x0, _, z0, x1, _, z1 = n["box"]
        area = (x1 - x0) * (z1 - z0)
        key = (n["label"], n.get("seg", 0))
        if key not in biggest or area > biggest[key][0]:
            biggest[key] = (area, n)
    for _, n in biggest.values():
        x0, _, z0, x1, _, z1 = n["box"]
        cx = segments[min(n.get("seg", 0), len(segments) - 1)]["x"] * widen
        # name beside the column, on the side the element reaches furthest
        side = x1 * widen if abs(x1 * widen - cx) >= abs(x0 * widen - cx) else x0 * widen
        x = (side + (cx + half if side > cx else cx - half)) / 2.0
        if abs(side - cx) <= half + 1e-6:
            x = cx
        _text(canvas, frame, x, (z0 + z1) / 2.0, n["label"], brush=C_NEIGHBOR_TEXT, size=10, bold=True)

    for s in segments:
        cx, base = s["x"] * widen, s["z"]
        clear, top = base + s["clear"], base + s["height"]
        for x in data["bars_x"]:
            _line(canvas, frame, (cx + x * widen, base), (cx + x * widen, top), C_BAR, 2)
        edge = s.get("edge")
        if edge:
            band_x0, band_x1 = cx - half - 0.17, cx - half - 0.05
            runs = _zone_runs(edge["tagged"])
            for i, (zone, first, last, count) in enumerate(runs):
                # continuous bands: each one reaches halfway to its neighbours
                lo = s.get("izaje_h", 0.0) if i == 0 else (runs[i - 1][2] + first) / 2.0
                hi = s["clear"] if i == len(runs) - 1 else (last + runs[i + 1][1]) / 2.0
                _rect(canvas, frame, band_x0, base + lo, band_x1, base + hi,
                      ZONE_BRUSHES[zone % len(ZONE_BRUSHES)])
                _text(canvas, frame, (band_x0 + band_x1) / 2.0, base + (lo + hi) / 2.0,
                      u"Z{}".format(zone + 1), size=10, bold=True)
                if (lo + hi) / 2.0 <= s["clear"] / 2.0 + 1e-6:  # spacing written once, bottom half
                    _text(canvas, frame, cx + half + 0.03, base + (lo + hi) / 2.0, _zone_label(edge, zone),
                          brush=C_DIM, size=10, anchor="left")
            for offset, zone in edge["tagged"]:
                _line(canvas, frame, (cx - half + 0.01, base + offset), (cx + half - 0.01, base + offset),
                      C_EDGE, 2)
        if s.get("dist_tag"):  # optional (Acero Columna): this span's distribution, editable
            _edit_text(canvas, frame, cx + half + 0.03, base + s["clear"] * 0.78, s.get("dist_label") or u"",
                       s["dist_tag"])
        conf = s.get("conf")
        if conf:
            for offset, _ in conf["tagged"]:
                _line(canvas, frame, (cx - half * 0.55, base + offset), (cx + half * 0.55, base + offset),
                      C_CONF, 1.5, dash=True)
        for offset in s.get("joint", []):
            _line(canvas, frame, (cx - half + 0.01, clear + offset), (cx + half - 0.01, clear + offset),
                  C_EDGE, 2)
        for offset in s.get("joint_conf", []):
            _line(canvas, frame, (cx - half * 0.55, clear + offset), (cx + half * 0.55, clear + offset),
                  C_CONF, 1.5, dash=True)

    # lap splices of the continuous bars: a band over the column, and one
    # label per cut (the diameters lapping there, each with its length)
    cx = segments[0]["x"] * widen
    cuts = {}
    for z0, z1, key in data.get("laps", []):
        _rect(canvas, frame, cx - half, z0, cx + half, z1, C_LAP)
        cuts.setdefault(z1, []).append((z0, key))
    for z1, items in sorted(cuts.items()):
        label = u"Empalme " + u" / ".join(u"Ø{} {:.2f}".format(key, z1 - z0) for z0, key in sorted(items))
        _text(canvas, frame, cx + half + 0.03, z1 - min(z1 - z0 for z0, _ in items) / 2.0,
              label, brush=C_LAP_TEXT, size=10, anchor="left")

    _foundation_ends(canvas, frame, data, segments, widen, half)
    _dimensions(canvas, frame, data)
    # below everything (a footing under the base included), one line each
    floor, u = _floor(data), _elevation_unit(data)
    clears = u" / ".join(u"{:.2f}".format(s["clear"]) for s in segments)
    _text(canvas, frame, 0.0, floor - 0.8 * u,
          u"{} {} m".format(u"Luz libre" if len(segments) == 1 else u"Luces libres (de abajo arriba):", clears),
          brush=C_DIM, size=10)
    if data.get("message"):
        _text(canvas, frame, 0.0, floor - 2.0 * u, data["message"], brush=_brush(192, 57, 43), size=10)


# --- 3D -----------------------------------------------------------------------

def _add_tube(mesh, a, b, radius, sides):
    """Append a cylinder from a to b (Point3D-like tuples) to `mesh`."""
    ax, ay, az = a
    bx, by, bz = b
    dx, dy, dz = bx - ax, by - ay, bz - az
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length < 1e-9:
        return
    ux, uy, uz = dx / length, dy / length, dz / length
    # any vector not parallel to the axis, then two normals
    px, py, pz = (0.0, 0.0, 1.0) if abs(uz) < 0.9 else (1.0, 0.0, 0.0)
    n1 = (uy * pz - uz * py, uz * px - ux * pz, ux * py - uy * px)
    l1 = math.sqrt(sum(c * c for c in n1))
    n1 = tuple(c / l1 for c in n1)
    n2 = (uy * n1[2] - uz * n1[1], uz * n1[0] - ux * n1[2], ux * n1[1] - uy * n1[0])
    base = mesh.Positions.Count
    for k in range(sides):
        ang = 2 * math.pi * k / sides
        cx = math.cos(ang) * radius
        cy = math.sin(ang) * radius
        off = (n1[0] * cx + n2[0] * cy, n1[1] * cx + n2[1] * cy, n1[2] * cx + n2[2] * cy)
        mesh.Positions.Add(Point3D(ax + off[0], ay + off[1], az + off[2]))
        mesh.Positions.Add(Point3D(bx + off[0], by + off[1], bz + off[2]))
        mesh.Normals.Add(Vector3D(off[0], off[1], off[2]))
        mesh.Normals.Add(Vector3D(off[0], off[1], off[2]))
    for k in range(sides):
        i0 = base + 2 * k
        i1 = base + 2 * ((k + 1) % sides)
        for idx in (i0, i1, i0 + 1, i1, i1 + 1, i0 + 1):
            mesh.TriangleIndices.Add(idx)


def _ear_triangles(polygon):
    """Index triples covering a simple polygon (ear clipping): right for
    concave outlines too (curved or L-shaped walls)."""
    n = len(polygon)
    area = sum(polygon[i][0] * polygon[(i + 1) % n][1] - polygon[(i + 1) % n][0] * polygon[i][1] for i in range(n))
    idx = list(range(n)) if area > 0 else list(range(n))[::-1]

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def inside(p, a, b, c):
        return cross(a, b, p) >= -1e-12 and cross(b, c, p) >= -1e-12 and cross(c, a, p) >= -1e-12

    triangles = []
    guard = 0
    while len(idx) > 3 and guard < 10000:
        guard += 1
        for k in range(len(idx)):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            a, b, c = polygon[i0], polygon[i1], polygon[i2]
            if cross(a, b, c) <= 1e-12:
                continue
            if any(inside(polygon[j], a, b, c) for j in idx if j not in (i0, i1, i2)):
                continue
            triangles.append((i0, i1, i2))
            idx.pop(k)
            break
        else:
            break
    if len(idx) == 3:
        triangles.append(tuple(idx))
    return triangles


def _add_prism(mesh, polygon, height, offset=(0.0, 0.0, 0.0)):
    """Section polygon extruded from 0 to height, moved by offset; the caps
    ear-clipped, so concave sections (walls) show right too."""
    n = len(polygon)
    dx, dy, dz = offset
    polygon = [(x + dx, y + dy) for x, y in polygon]
    base = mesh.Positions.Count
    for z in (dz, dz + height):
        for x, y in polygon:
            mesh.Positions.Add(Point3D(x, y, z))
    top = base + n
    for i, j, k in _ear_triangles(polygon):
        for idx in (base + i, base + k, base + j, top + i, top + j, top + k):
            mesh.TriangleIndices.Add(idx)
    for k in range(n):
        a, b = k, (k + 1) % n
        for idx in (base + a, base + b, top + b, base + a, top + b, top + a):
            mesh.TriangleIndices.Add(idx)


def _material(color, specular=True):
    group = MaterialGroup()
    group.Children.Add(DiffuseMaterial(SolidColorBrush(color)))
    if specular:
        group.Children.Add(SpecularMaterial(SolidColorBrush(Colors.White), 30))
    return group


class Scene3D(object):
    """The column and its rebar in a Viewport3D, with an orbit camera:
    left drag orbits, wheel zooms, middle drag pans, fit() refits."""

    def __init__(self, viewport):
        self.viewport = viewport
        self.camera = PerspectiveCamera()
        self.camera.FieldOfView = 40
        self.camera.UpDirection = Vector3D(0, 0, 1)
        viewport.Camera = self.camera
        self.visual = ModelVisual3D()
        viewport.Children.Add(self.visual)
        self.target = (0.0, 0.0, 1.0)
        self.distance = 5.0
        self.azimuth = 40.0
        self.elevation = 22.0
        self._drag = None
        self._extent = None

    # camera
    def _update_camera(self):
        az, el = math.radians(self.azimuth), math.radians(self.elevation)
        tx, ty, tz = self.target
        dx = math.cos(el) * math.cos(az)
        dy = math.cos(el) * math.sin(az)
        dz = math.sin(el)
        pos = (tx + dx * self.distance, ty + dy * self.distance, tz + dz * self.distance)
        self.camera.Position = Point3D(*pos)
        self.camera.LookDirection = Vector3D(tx - pos[0], ty - pos[1], tz - pos[2])

    def fit(self):
        if self._extent is None:
            return
        if len(self._extent) == 3:  # a beam: (length, depth, "beam") along X
            length, depth, _ = self._extent
            self.target = (length / 2.0, 0.0, 0.0)
            w = self.viewport.ActualWidth or 1.0
            h = self.viewport.ActualHeight or 1.0
            tan_h = math.tan(math.radians(self.camera.FieldOfView / 2.0))
            tan_v = tan_h * h / w
            self.distance = max(length * 0.62 / tan_h, depth * 1.2 / tan_v) + depth
            self.azimuth, self.elevation = -65.0, 20.0  # from the side, a little above
            self._update_camera()
            return
        width, height = self._extent
        self.target = (0.0, 0.0, height / 2.0)
        # WPF's FieldOfView is horizontal: the vertical one follows the
        # viewport's aspect, and the column must fit both ways.
        w = self.viewport.ActualWidth or 1.0
        h = self.viewport.ActualHeight or 1.0
        tan_h = math.tan(math.radians(self.camera.FieldOfView / 2.0))
        tan_v = tan_h * h / w
        self.distance = max(height * 0.56 / tan_v, width * 0.9 / tan_h) + width
        self.azimuth, self.elevation = 40.0, 22.0
        self._update_camera()

    def wheel(self, delta):
        self.distance *= 0.87 if delta > 0 else 1 / 0.87
        self._update_camera()

    def start_drag(self, point, orbit):
        self._drag = (point, orbit, self.azimuth, self.elevation, self.target)

    def drag(self, point):
        if self._drag is None:
            return False
        start, orbit, az0, el0, target0 = self._drag
        dx, dy = point.X - start.X, point.Y - start.Y
        if orbit:
            self.azimuth = az0 - dx * 0.5
            self.elevation = max(-85.0, min(85.0, el0 + dy * 0.5))
        else:
            az = math.radians(self.azimuth)
            right = (-math.sin(az), math.cos(az))
            k = self.distance / 600.0
            tx, ty, tz = target0
            self.target = (tx - right[0] * dx * k, ty - right[1] * dx * k, tz + dy * k)
        self._update_camera()
        return True

    def end_drag(self):
        self._drag = None

    # model
    def build(self, data, detail):
        """`data`: polygon (section, m), height, bars [(x, y, radius)],
        loops [(kind, [(x, y)...], closed, [z...], radius)] for stirrups and
        ties. detail: Bajo (bars as lines), Medio (colored lines inside the
        concrete), Alto (solid bars at their real diameter)."""
        group = Model3DGroup()
        group.Children.Add(AmbientLight(_color(90, 90, 90)))
        group.Children.Add(DirectionalLight(Colors.White, Vector3D(-0.6, -0.8, -1.0)))
        group.Children.Add(DirectionalLight(_color(120, 120, 120), Vector3D(0.7, 0.5, 0.3)))
        if data is None:
            self.visual.Content = group
            return
        solid = detail == u"Alto"
        # "line" bars: thick enough to read as continuous lines at the
        # distance the whole column is seen from
        thin = max(0.004, data["height"] / 350.0)
        sides = 10 if solid else 5
        colors = {
            "longitudinal": _color(60, 60, 60),
            "borde": _color(214, 120, 60),
            "confinamiento": _color(40, 150, 90),
            "izaje": _color(142, 68, 173),
        }
        if detail == u"Bajo":
            colors = dict((k, _color(50, 50, 50)) for k in colors)
        meshes = dict((k, MeshGeometry3D()) for k in colors)
        segments = _segments(data)  # stacked columns (loops come placed)
        if data.get("bar_paths"):
            # continuous bars cut and lapped, the lower bar cranked
            for points, radius in data["bar_paths"]:
                for a, b in zip(points, points[1:]):
                    _add_tube(meshes["longitudinal"], a, b, radius if solid else thin, sides)
        else:
            for s in segments:
                for x, y, radius in data["bars"]:
                    _add_tube(meshes["longitudinal"], (x + s["x"], y + s["y"], s["z"]),
                              (x + s["x"], y + s["y"], s["z"] + s["height"]), radius if solid else thin, sides)
        for s in segments:  # a wall's horizontal bars, into the end columns
            horiz = s.get("horiz") or {}
            r = horiz.get("radius", 0.005) if solid else thin * 0.8
            for path in horiz.get("paths") or []:
                for z in horiz.get("levels") or []:
                    for a, b in zip(path, path[1:]):
                        _add_tube(meshes["borde"], (a[0] + s["x"], a[1] + s["y"], s["z"] + z),
                                  (b[0] + s["x"], b[1] + s["y"], s["z"] + z), r, sides)
        for kind, pts, closed, zs, radius in data["loops"]:
            r = radius if solid else thin * 0.8
            count = len(pts) if closed else len(pts) - 1
            for z in zs:
                for k in range(count):
                    a, b = pts[k], pts[(k + 1) % len(pts)]
                    _add_tube(meshes[kind], (a[0], a[1], z), (b[0], b[1], z), r, sides)
        for kind, mesh in meshes.items():
            if mesh.Positions.Count:
                group.Children.Add(GeometryModel3D(mesh, _material(colors[kind], solid)))
        neighbors = data.get("neighbors") or []
        if neighbors:
            # beams, slabs, footings... touching the column, see-through gray
            mesh = MeshGeometry3D()
            for n in neighbors:
                for a, b, c in n["triangles"]:
                    base = mesh.Positions.Count
                    for x, y, z in (a, b, c):
                        mesh.Positions.Add(Point3D(x, y, z))
                    for idx in (base, base + 1, base + 2):
                        mesh.TriangleIndices.Add(idx)
            gray = DiffuseMaterial(SolidColorBrush(_color(150, 155, 165, 110)))
            model = GeometryModel3D(mesh, gray)
            model.BackMaterial = gray
            group.Children.Add(model)
        if detail != u"Bajo":
            concrete = MeshGeometry3D()
            for s in segments:
                _add_prism(concrete, data["polygon"], s["height"], (s["x"], s["y"], s["z"]))
            glass = DiffuseMaterial(SolidColorBrush(_color(170, 180, 195, 70)))
            model = GeometryModel3D(concrete, glass)
            model.BackMaterial = glass
            group.Children.Add(model)
        self.visual.Content = group
        xs = [p[0] for p in data["polygon"]]
        ys = [p[1] for p in data["polygon"]]
        extent = (max(max(xs) - min(xs), max(ys) - min(ys)), data["height"])
        if self._extent is None or self._extent != extent:
            self._extent = extent
            self.fit()


# --- Beams ("Acero Viga") ------------------------------------------------------
# Beam data is in the beam line's local frame: x across, y up (from the
# section center), s along the axis (m). The 3D scene puts s on X, x on Y
# and y on Z; the elevation draws s across and y up.

def _add_beam_prism(mesh, polygon, s0, s1):
    """The section polygon swept along the beam from s0 to s1."""
    n = len(polygon)
    base = mesh.Positions.Count
    cx = sum(p[0] for p in polygon) / n
    cy = sum(p[1] for p in polygon) / n
    for s in (s0, s1):
        mesh.Positions.Add(Point3D(s, cx, cy))
        for x, y in polygon:
            mesh.Positions.Add(Point3D(s, x, y))
    top = base + n + 1
    for k in range(n):
        a, b = 1 + k, 1 + (k + 1) % n
        for idx in (base, base + a, base + b, top, top + b, top + a):
            mesh.TriangleIndices.Add(idx)
        for idx in (base + a, top + b, base + b, base + a, top + a, top + b):
            mesh.TriangleIndices.Add(idx)


def _add_beam_piece(mesh, s0, poly0, s1, poly1):
    """A stretch of beam from section poly0 at s0 to poly1 at s1 (the same
    corners, moved: a haunch)."""
    n = len(poly0)
    base = mesh.Positions.Count
    for s, poly in ((s0, poly0), (s1, poly1)):
        cx = sum(p[0] for p in poly) / n
        cy = sum(p[1] for p in poly) / n
        mesh.Positions.Add(Point3D(s, cx, cy))
        for x, y in poly:
            mesh.Positions.Add(Point3D(s, x, y))
    top = base + n + 1
    for k in range(n):
        a, b = 1 + k, 1 + (k + 1) % n
        for idx in (base, base + a, base + b, top, top + b, top + a):
            mesh.TriangleIndices.Add(idx)
        for idx in (base + a, top + b, base + b, base + a, top + a, top + b):
            mesh.TriangleIndices.Add(idx)


def _interp(points, s):
    """Piecewise-linear value at s of [(s, value)] (flat beyond the ends)."""
    if s <= points[0][0]:
        return points[0][1]
    for (s0, v0), (s1, v1) in zip(points, points[1:]):
        if s <= s1:
            return v0 if s1 - s0 < 1e-9 else v0 + (v1 - v0) * (s - s0) / (s1 - s0)
    return points[-1][1]


def build_beam(scene, data, detail):
    """Fill a Scene3D with a beam line: `data` polygon, ranges [(s0, s1)]
    of its elements, length, bar_paths [(points (x, y, s), radius)], loops
    [(kind, [(x, y)], closed, [s...], radius)], supports [triangles in
    (x, y, s)]."""
    group = Model3DGroup()
    group.Children.Add(AmbientLight(_color(90, 90, 90)))
    group.Children.Add(DirectionalLight(Colors.White, Vector3D(-0.6, -0.8, -1.0)))
    group.Children.Add(DirectionalLight(_color(120, 120, 120), Vector3D(0.7, 0.5, 0.3)))
    if data is None:
        scene.visual.Content = group
        return
    solid = detail == u"Alto"
    thin = max(0.004, data["length"] / 450.0)
    sides = 10 if solid else 5
    colors = {"longitudinal": _color(60, 60, 60), "borde": _color(214, 120, 60),
              "confinamiento": _color(40, 150, 90)}
    if detail == u"Bajo":
        colors = dict((k, _color(50, 50, 50)) for k in colors)
    meshes = dict((k, MeshGeometry3D()) for k in colors)
    for points, radius in data.get("bar_paths") or []:
        for a, b in zip(points, points[1:]):
            _add_tube(meshes["longitudinal"], (a[2], a[0], a[1]), (b[2], b[0], b[1]),
                      radius if solid else thin, sides)
    for kind, pts, closed, ss, radius in data.get("loops") or []:
        r = radius if solid else thin * 0.8
        count = len(pts) if closed else len(pts) - 1
        for s in ss:
            for k in range(count):
                a, b = pts[k], pts[(k + 1) % len(pts)]
                _add_tube(meshes[kind], (s, a[0], a[1]), (s, b[0], b[1]), r, sides)
    for kind, mesh in meshes.items():
        if mesh.Positions.Count:
            group.Children.Add(GeometryModel3D(mesh, _material(colors[kind], solid)))
    triangles = data.get("supports_mesh") or []
    if triangles:
        mesh = MeshGeometry3D()
        for tri in triangles:
            base = mesh.Positions.Count
            for x, y, s in tri:
                mesh.Positions.Add(Point3D(s, x, y))
            for idx in (base, base + 1, base + 2):
                mesh.TriangleIndices.Add(idx)
        gray = DiffuseMaterial(SolidColorBrush(_color(150, 155, 165, 110)))
        model = GeometryModel3D(mesh, gray)
        model.BackMaterial = gray
        group.Children.Add(model)
    if detail != u"Bajo":
        concrete = MeshGeometry3D()
        if data.get("pieces"):  # the real shape, a haunch included
            for s0, poly0, s1, poly1 in data["pieces"]:
                _add_beam_piece(concrete, s0, poly0, s1, poly1)
        else:
            for s0, s1 in data["ranges"]:
                _add_beam_prism(concrete, data["polygon"], s0, s1)
        glass = DiffuseMaterial(SolidColorBrush(_color(170, 180, 195, 70)))
        model = GeometryModel3D(concrete, glass)
        model.BackMaterial = glass
        group.Children.Add(model)
    scene.visual.Content = group
    ys = [p[1] for p in data["polygon"]]
    extent = (data["length"], max(ys) - min(ys), "beam")
    if scene._extent is None or scene._extent != extent:
        scene._extent = extent
        scene.fit()


def _beam_unit(data):
    return max(data["length"], 1.0) / 45.0


def _beam_deepen(data):
    """Vertical exaggeration of the beam elevation: a long beam at true
    scale is a thin strip, so its depth is drawn up to 4 times deeper."""
    ys = [p[1] for p in data["polygon"]]
    depth = max(max(ys) - min(ys), 0.05)
    return max(1.0, min(4.0, data["length"] / (depth * 12.0)))


def beam_elevation_extent(data):
    """(s0, y0, s1, y1) of the beam elevation drawing."""
    u = _beam_unit(data)
    k = _beam_deepen(data)
    ys = [p[1] * k for p in data["polygon"]]
    ss = [0.0, data["length"]] + [f["s0"] for f in data["supports"]] + [f["s1"] for f in data["supports"]]
    ss += [p[2] for pts, _ in data["bar_paths"] for p in pts]
    ss += [m["s0"] for m in data.get("mixed") or []] + [m["s1"] for m in data.get("mixed") or []]
    top_rows, bottom_rows = data.get("cota_rows") or (0, 0)  # Acero Viga's extra bars' dimension rows
    room = 2.0 * u if data.get("extras") or data.get("cuts") else 0.0
    room_top = (room + (2.0 * u if data.get("kinds") or data.get("mixed") else 0.0)  # the kind labels
                + (3.0 * u if data.get("mixed") else 0.0))  # the neighbors' two-line labels over them
    if data.get("mixed"):  # the neighbors' bars' anchorage dimensions: one more row each side
        room += 1.2 * u
        room_top += 1.2 * u
    side = 7 * u if data.get("hooks") else 2 * u  # room for the "Gancho 0.20" labels
    s0, y0 = min(ss) - side, min(ys) - 9 * u - room - 1.1 * u * bottom_rows - (2.2 * u if bottom_rows else 0.0)
    s1, y1 = max(ss) + side, max(ys) + 6 * u + room_top + 1.1 * u * top_rows
    for pts in data.get("partners") or []:  # the other water of a sloped roof
        s0, s1 = min([s0] + [p[0] for p in pts]), max([s1] + [p[0] for p in pts])
        y0, y1 = min([y0] + [p[1] * k for p in pts]), max([y1] + [p[1] * k for p in pts])
    return (s0, y0, s1, y1)


def beam_cota_y(data, face, row):
    """Drawing height of the dimension line of an extra bar (Acero Viga):
    over the beam for the top ones, under the span dimensions for the
    bottom ones, one row each."""
    u = _beam_unit(data)
    k = _beam_deepen(data)
    ys = [p[1] * k for p in data["polygon"]]
    if face == u"sup":
        return max(ys) + (1.4 + 1.1 * row) * u
    return min(ys) - (7.4 + 1.1 * row) * u  # under the span dimensions and their caption


def draw_beam_elevation(canvas, data, frame):
    """Beam line elevation: its supports (columns and walls reaching past
    it, crossing beams), the concrete of its elements, the stirrups of
    every clear span at their places with the zones as colored bands
    (Z1, Z2...) under the beam, the longitudinal bars with their hooks and
    laps, and the clear spans dimensioned under everything.

    `data`: polygon, length, ranges, supports [{"label", "s0", "s1"}],
    spans [{"a", "b", "edge", "conf"}] (families as in draw_elevation,
    "tagged" measured from a), bar_paths [(points (x, y, s), radius)],
    laps [(s0, s1, key, top)], cover, message."""
    canvas.Children.Clear()
    if data is None:
        return
    u = _beam_unit(data)
    k = _beam_deepen(data)  # heights drawn k times (lengths true)
    ys = [p[1] * k for p in data["polygon"]]
    y0, y1 = min(ys), max(ys)
    # supports behind: columns and walls run on past the beam; names at
    # alternating heights so neighbours don't write over each other
    for index, f in enumerate(sorted(data["supports"], key=lambda f: f["s0"])):
        reach = 0.0 if f["label"] == u"VIGA" else 2.5 * u
        tan = math.tan(math.radians(data.get("tilt") or 0.0))
        if abs(tan) > 0.01:
            # a sloped beam's elevation is turned to its slope: the support,
            # plumb in the model, drawn leaning back so it shows plumb
            c = (f["s0"] + f["s1"]) / 2.0
            half = max(0.05, (f["s1"] - f["s0"] - abs(tan) * (y1 - y0)) / 2.0)
            ya, yb = y0 - reach, (y0 if f.get("under") else y1 + reach)  # one under the beam stops at it
            _polygon(canvas, frame, [(c - half + ya * tan, ya), (c + half + ya * tan, ya),
                                     (c + half + yb * tan, yb), (c - half + yb * tan, yb)],
                     C_NEIGHBOR, C_NEIGHBOR_EDGE)
        else:
            _rect(canvas, frame, f["s0"], y0 - reach, f["s1"], y1 + reach, C_NEIGHBOR, C_NEIGHBOR_EDGE)
        lift = 1.1 * u * (data.get("cota_rows") or (0, 0))[0]  # over the extra bars' dimensions
        _text(canvas, frame, (f["s0"] + f["s1"]) / 2.0, y1 + 3.3 * u + lift + (index % 2) * 1.2 * u, f["label"],
              brush=C_NEIGHBOR_TEXT, size=9, bold=True)
    for pts in data.get("partners") or []:  # the other water of a sloped roof, as in the project
        _polygon(canvas, frame, [(p[0], p[1] * k) for p in pts], C_NEIGHBOR, C_NEIGHBOR_EDGE)
    for a, b in data.get("other_stirrups") or []:  # its stirrups too
        _line(canvas, frame, (a[0], a[1] * k), (b[0], b[1] * k), C_EDGE, 1)
        cs = sum([p[0] for p in pts]) / len(pts)
        cy = sum([p[1] for p in pts]) / len(pts) * k
        _text(canvas, frame, cs, cy, u"VIGA (otra agua)", brush=C_NEIGHBOR_TEXT, size=9, bold=True)
    if data.get("outlines"):  # the real outline, a haunch included
        for outline in data["outlines"]:
            _polygon(canvas, frame, [(s, y * k) for s, y in outline], C_CONCRETE, C_BAR)
    else:
        for s0, s1 in data["ranges"]:
            _rect(canvas, frame, s0, y0, s1, y1, C_CONCRETE, C_BAR)
    bottom = data.get("bottom") or [(0.0, y0 / k)]
    top = data.get("top") or [(0.0, y1 / k)]
    cover = (data.get("cover") or 0.04) * k
    band0, band1 = y0 - 1.6 * u, y0 - 0.6 * u
    for span in data["spans"]:
        a, b = span["a"], span["b"]
        edge = span.get("edge")
        if edge:
            runs = _zone_runs(edge["tagged"])
            for i, (zone, first, last, count) in enumerate(runs):
                lo = 0.0 if i == 0 else (runs[i - 1][2] + first) / 2.0
                hi = (b - a) if i == len(runs) - 1 else (last + runs[i + 1][1]) / 2.0
                _rect(canvas, frame, a + lo, band0, a + hi, band1, ZONE_BRUSHES[zone % len(ZONE_BRUSHES)])
                if hi - lo > 1.5 * u:
                    _text(canvas, frame, a + (lo + hi) / 2.0, (band0 + band1) / 2.0,
                          u"Z{}".format(zone + 1), size=9, bold=True)
            for offset, _ in edge["tagged"]:
                sb, st = _interp(bottom, a + offset) * k, _interp(top, a + offset) * k
                _line(canvas, frame, (a + offset, sb + cover * 0.5), (a + offset, st - cover * 0.5), C_EDGE, 1.5)
        conf = span.get("conf")
        if conf:
            for offset, _ in conf["tagged"]:
                sb, st = _interp(bottom, a + offset) * k, _interp(top, a + offset) * k
                _line(canvas, frame, (a + offset, sb + cover), (a + offset, st - cover), C_CONF, 1, dash=True)
    # Acero Viga: the beams of other types next to it (a flat beam past this
    # one) with their own stirrups - under the bars, which may run into them
    for m in data.get("mixed") or []:
        if m.get("poly"):  # sloped against this beam: its real outline, stirrups square to it
            _polygon(canvas, frame, [(s, y * k) for s, y in m["poly"]], _brush(236, 228, 214), _brush(150, 120, 80))
            for sa, ya, sb, yb in m.get("segs") or []:
                _line(canvas, frame, (sa, ya * k), (sb, yb * k), C_EDGE, 1.5)
            continue
        _rect(canvas, frame, m["s0"], m["y0"] * k, m["s1"], m["y1"] * k, _brush(236, 228, 214), _brush(150, 120, 80))
        for s in m.get("stirrups") or []:  # its own stirrups, as its type sets them
            _line(canvas, frame, (s, m["y0"] * k + cover * 0.5), (s, m["y1"] * k - cover * 0.5), C_EDGE, 1.5)
    # their main bars as generated - running on into this beam - (violet;
    # the one clicked orange, with how far it gets inside this beam to edit)
    picked = data.get("nb_selected")
    for m in data.get("mixed") or []:
        for item in m.get("bars") or []:
            on = picked == (item["tag"], item["face"])
            for pts in item["paths"]:
                for p, q in zip(pts, pts[1:]):
                    if on:
                        _line(canvas, frame, (p[2], p[1] * k), (q[2], q[1] * k), _brush(255, 200, 80), 7)
                    _line(canvas, frame, (p[2], p[1] * k), (q[2], q[1] * k),
                          _brush(240, 140, 20) if on else _brush(120, 60, 170), 2.5 if on else 1.6)
            # its anchorage inside this beam dimensioned from the support face, as
            # on a drawing (ticks at the face and at the bar's end); click the value
            if item.get("inside", 0.0) > 0.005 or on:
                ss = [p[2] for pts in item["paths"] for p in pts]
                before = max(ss) <= data["length"] / 2.0
                face_s = 0.0 if before else data["length"]
                end_s = face_s + item.get("inside", 0.0) * (1.0 if before else -1.0)
                rows_top, rows_bot = data.get("cota_rows") or (0, 0)
                yc = beam_cota_y(data, item["face"], rows_top if item["face"] == u"sup" else rows_bot)
                dim = _brush(240, 140, 20) if on else _brush(120, 60, 170)
                yb = (y1 + 0.1 * u) if item["face"] == u"sup" else (y0 - 0.1 * u)
                _line(canvas, frame, (face_s, yc), (end_s, yc), dim, 1)
                for s in (face_s, end_s):
                    _line(canvas, frame, (s, yc + 0.45 * u), (s, yc - 0.45 * u), dim, 1)
                    _line(canvas, frame, (s - 0.25 * u, yc - 0.25 * u), (s + 0.25 * u, yc + 0.25 * u), dim, 2)
                    _line(canvas, frame, (s, yc), (s, yb), _brush(200, 190, 220), 0.6, dash=True)
                _edit_text(canvas, frame, (face_s + end_s) / 2.0 - 0.8 * u, yc + 0.55 * u,
                           u"{:.2f}".format(item.get("inside", 0.0)), u"nbl:{}:{}".format(item["tag"], item["face"]))
                if on:  # the clicked bar: its bend at that end, to edit
                    _edit_text(canvas, frame, end_s + (0.3 * u if before else -4.2 * u), yc + 0.55 * u,
                               u"Doblez {:.2f}".format(item.get("leg", 0.0)),
                               u"nbh:{}:{}".format(item["tag"], item["face"]))
                    _edit_text(canvas, frame, end_s + (0.3 * u if before else -4.2 * u), yc + 1.75 * u,
                               u"Quitar (Supr)", u"nbx:{}:{}".format(item["tag"], item["face"]))
                # chained on: the bar's stretch in the flat beam (its far end to the
                # support face, the column included) and the whole bar's length
                far_s = min(ss) if before else max(ss)
                _line(canvas, frame, (far_s, yc), (face_s, yc), dim, 1)
                _line(canvas, frame, (far_s, yc + 0.45 * u), (far_s, yc - 0.45 * u), dim, 1)
                _line(canvas, frame, (far_s - 0.25 * u, yc - 0.25 * u), (far_s + 0.25 * u, yc + 0.25 * u), dim, 2)
                _line(canvas, frame, (far_s, yc), (far_s, yb), _brush(200, 190, 220), 0.6, dash=True)
                _text(canvas, frame, (far_s + face_s) / 2.0, yc + 0.85 * u, u"{:.2f}".format(abs(face_s - far_s)),
                      brush=dim, size=9)
                _text(canvas, frame, (far_s + end_s) / 2.0, yc - 0.9 * u,
                      u"Bastón L = {:.2f}".format(abs(end_s - far_s)), brush=dim, size=9, bold=True)
    # longitudinal bars (seen from the side: hooks and cranks show)
    for points, radius in data["bar_paths"]:
        for p, q in zip(points, points[1:]):
            _line(canvas, frame, (p[2], p[1] * k), (q[2], q[1] * k), C_BAR, 1.6)
    # Acero Viga: this beam's main bars into the neighbor beam in line, from the
    # support face to the bar's end - the value clicked to set it
    for item in data.get("main_into") or []:
        rows_top, rows_bot = data.get("cota_rows") or (0, 0)
        top_face = item["face"] == u"sup"
        yc = beam_cota_y(data, item["face"], (rows_top if top_face else rows_bot) + 1)
        dim = _brush(20, 90, 160)
        yb = (y1 + 0.1 * u) if top_face else (y0 - 0.1 * u)
        a, b = item["face_s"], item["end_s"]
        _line(canvas, frame, (a, yc), (b, yc), dim, 1)
        for s in (a, b):
            _line(canvas, frame, (s, yc + 0.45 * u), (s, yc - 0.45 * u), dim, 1)
            _line(canvas, frame, (s - 0.25 * u, yc - 0.25 * u), (s + 0.25 * u, yc + 0.25 * u), dim, 2)
            _line(canvas, frame, (s, yc), (s, yb), _brush(190, 205, 225), 0.6, dash=True)
        _edit_text(canvas, frame, (a + b) / 2.0 - 1.6 * u, yc + 0.55 * u,
                   u"{} {:.2f}".format(u"Entra" , item["inside"]),
                   u"into:{}:{}".format(item["face"], item["end"]))
    # Acero Viga: the main bars of the face clicked, orange, with their ends
    # to edit - "Largo +0.00" (longer / shorter there) and "Doblez" (its leg)
    face = data.get("main_selected")
    main = (data.get("main") or {}).get(face) if face else None
    if main:
        for pts in main["paths"]:
            for p, q in zip(pts, pts[1:]):
                _line(canvas, frame, (p[2], p[1] * k), (q[2], q[1] * k), _brush(255, 200, 80), 7)
                _line(canvas, frame, (p[2], p[1] * k), (q[2], q[1] * k), _brush(240, 140, 20), 2.5)
        edit = main.get("edit") or {}
        y_lab = (y1 + 1.2 * u) if face == u"sup" else (y0 - 4.6 * u)
        for end, s_end in ((0, main["ends"][0]), (1, main["ends"][1])):
            d = main["shown"][end] if main.get("shown") else float(edit.get("d{}".format(end)) or 0.0)
            x = s_end - (4.0 * u if end == 0 else -0.3 * u)
            _edit_text(canvas, frame, x, y_lab, u"Largo {:+.2f}".format(d), u"main:{}:d{}".format(face, end))
            _edit_text(canvas, frame, x, y_lab - 1.1 * u, u"Doblez {:.2f}".format(main["legs"][end]),
                       u"main:{}:h{}".format(face, end))
    # laps, one label each
    for s0, s1, key, top in data["laps"]:
        yb = y1 - cover - 0.6 * u if top else y0 + cover
        _rect(canvas, frame, s0, yb, s1, yb + 0.6 * u, C_LAP)
        _text(canvas, frame, (s0 + s1) / 2.0, (yb + 1.5 * u) if top else (yb - 0.9 * u),
              u"Emp. Ø{} {:.2f}".format(key, s1 - s0), brush=C_LAP_TEXT, size=9)
    # Acero Viga's per-beam settings (only when the data holds them): extra
    # bars with their editable labels, each span's own stirrups, the cuts
    # the hook legs at the beam ends: click to change them (0 = straight)
    for s_end, leg, tag in data.get("hooks") or []:
        text = u"Gancho {:.2f}".format(leg) if leg > 0 else u"Recto"
        shift = -5.6 * u if s_end < data["length"] / 2.0 else 0.4 * u  # outside the beam end
        _edit_text(canvas, frame, s_end + shift, (y0 + y1) / 2.0 + 0.3 * u, text, tag)
    for extra in data.get("extras") or []:
        color = _brush(226, 75, 74) if extra["face"] == u"sup" else _brush(29, 158, 117)
        selected = data.get("selected") == extra.get("index")
        pts = extra["path"]
        for p, q in zip(pts, pts[1:]):
            if selected:  # a halo under the selected one
                _line(canvas, frame, (p[2], p[1] * k), (q[2], q[1] * k), _brush(255, 200, 80), 8)
            _line(canvas, frame, (p[2], p[1] * k), (q[2], q[1] * k), _brush(240, 140, 20) if selected else color, 3)
        # its own dimension line, as on a drawing: ticks at both ends (drag
        # them), the length (click to change it) and the bars (click to edit)
        # its dimensions, always from a column face out / in to its ends
        dim = _brush(150, 150, 30)
        yb = (y1 + 0.1 * u) if extra["face"] == u"sup" else (y0 - 0.1 * u)
        cotas = extra.get("cotas") or [{"lo": extra["s0"], "hi": extra["s1"], "row": extra["row"], "tag": extra["len_tag"]}]
        for c in cotas:
            yc = beam_cota_y(data, extra["face"], c["row"])
            lo, hi = c["lo"], c["hi"]
            _line(canvas, frame, (lo, yc), (hi, yc), dim, 1)
            for s in (lo, hi):
                _line(canvas, frame, (s, yc + 0.45 * u), (s, yc - 0.45 * u), dim, 1)
                _line(canvas, frame, (s - 0.25 * u, yc - 0.25 * u), (s + 0.25 * u, yc + 0.25 * u), dim, 2)
                _line(canvas, frame, (s, yc), (s, yb), _brush(200, 200, 160), 0.6, dash=True)
            _edit_text(canvas, frame, (lo + hi) / 2.0 - 0.6 * u, yc + 0.55 * u, u"{:.2f}".format(hi - lo), c["tag"])
        yl = beam_cota_y(data, extra["face"], extra["row"])
        _edit_text(canvas, frame, max(c["hi"] for c in cotas) + 0.3 * u, yl, extra["label"], extra["tag"])
    hook = data.get("draft_hook")
    if hook:  # a baston's hook being drawn: down / up from its end
        s_h, y_bar, leg, face = hook
        y_to = y_bar - leg if face == u"sup" else y_bar + leg
        _line(canvas, frame, (s_h, y_bar * k), (s_h, y_to * k), _brush(230, 80, 30), 3, dash=True)
        _text(canvas, frame, s_h + 1.6 * u, (y_bar + y_to) / 2.0 * k, u"Gancho {:.2f}".format(leg),
              brush=_brush(230, 80, 30), size=10, bold=True)
    draft = data.get("draft")
    if draft:  # an extra being drawn: from its first click to the mouse
        s0, s1, face = draft
        yb = (y1 - (data.get("cover") or 0.04) * k * 1.6) if face == u"sup" else (y0 + (data.get("cover") or 0.04) * k * 1.6)
        _line(canvas, frame, (s0, yb), (s1, yb), _brush(230, 80, 30), 3, dash=True)
        _text(canvas, frame, (s0 + s1) / 2.0, yb + (1.0 * u if face == u"sup" else -1.0 * u),
              u"{:.2f} m".format(abs(s1 - s0)), brush=_brush(230, 80, 30), size=10, bold=True)
    for a, b, text, tag in data.get("span_labels") or []:
        _edit_text(canvas, frame, a + 0.2 * u, y0 - 2.25 * u, text, tag)
    # Acero Viga: each span's kind over it, and the picked beams of other
    # types on this axis (a flat beam past a deep one) - click one to open it
    lift = 1.1 * u * (data.get("cota_rows") or (0, 0))[0]
    y_kind = y1 + 6.0 * u + lift
    for s_mid, text in data.get("kinds") or []:
        _text(canvas, frame, s_mid, y_kind, text, brush=_brush(160, 30, 30), size=11, bold=True)
    for m in data.get("mixed") or []:
        # its label over it, in two lines, above the kinds' row (never over a span's)
        width = 3.6 * u
        x = (m["s0"] + m["s1"]) / 2.0 - width / 2.0
        _edit_text(canvas, frame, x, y_kind + 2.2 * u, m["label"] + u"\n(clic: editar)", m["tag"])
    for s, number in data.get("cuts") or []:
        _line(canvas, frame, (s, y1 + 1.0 * u), (s, y0 - 1.0 * u), _brush(127, 119, 221), 1.5, dash=True)
        _text(canvas, frame, s, y1 + 1.6 * u, u"{}".format(number), brush=_brush(83, 74, 183), size=10, bold=True)
    # clear spans dimensioned under everything
    ydim = y0 - 3.2 * u
    for span in data["spans"]:
        a, b = span["a"], span["b"]
        for s in (a, b):
            _line(canvas, frame, (s, y0 - 0.3 * u), (s, ydim - 0.3 * u), C_DIM, 0.8)
            _line(canvas, frame, (s - 0.25 * u, ydim - 0.25 * u), (s + 0.25 * u, ydim + 0.25 * u), C_DIM, 1.2)
        _line(canvas, frame, (a, ydim), (b, ydim), C_DIM, 1)
        _text(canvas, frame, (a + b) / 2.0, ydim - 0.8 * u, u"{:.2f}".format(b - a), brush=C_DIM, size=10)
    _text(canvas, frame, data["length"] / 2.0, ydim - 2.6 * u,
          u"Luces libres entre caras de apoyo (m)", brush=C_DIM, size=10)
    if data.get("message"):
        _text(canvas, frame, data["length"] / 2.0,
              ydim - 4.2 * u - (1.1 * u * (data.get("cota_rows") or (0, 0))[1] + (2.2 * u if (data.get("cota_rows") or (0, 0))[1] else 0.0)), data["message"],
              brush=_brush(192, 57, 43), size=10)
