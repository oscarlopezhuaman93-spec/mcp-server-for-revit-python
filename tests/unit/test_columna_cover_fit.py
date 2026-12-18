"""Acero Columna: steel on the cover line of a section that is no rectangle."""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "revit_mcp"))
import columna_spec as rs  # noqa: E402

L = [(0.011, 0.547), (0.0, -0.239), (0.289, -0.229), (0.3, -0.529), (-0.3, -0.55), (-0.289, 0.55)]
D38, D58 = u'3/8"', u'5/8"'
DS, RB = rs.BAR_DIAMETERS_MM[D38] / 1000.0, rs.BAR_DIAMETERS_MM[D58] / 2000.0


def near_cover(points, wrap=0.0):
    lines = rs.cover_lines(L, 0.04 + DS + wrap)
    return [min(rs._line_dist(p, ln) for ln in lines) for p in points]


def drawn():
    d = rs.empty_design()
    d["stirrups"] = [(rs.KIND_EDGE, [(0.24, -0.29), (-0.24, -0.31), (-0.24, -0.49), (0.24, -0.48)], 0.0, False),
                     ("confinamiento", [(-0.15, 0.49), (-0.24, 0.49), (-0.24, -0.49), (-0.14, -0.49)], 0.0, True)]
    d["bars"] = [(-0.2321, 0.336, D58), (-0.2321, -0.0402, D58), (0.2321, -0.4722, D58), (0.0, -0.30, D58)]
    d["ties"] = [("confinamiento", (-0.2321, 0.336), (-0.0611, 0.336))]
    return d


def test_click_snaps_to_corner_line_or_stays():
    p = rs.snap_to_cover_lines((-0.24, -0.49), L, 0.04, D38)
    assert sorted(rs._line_dist(p, ln) for ln in rs.cover_lines(L, 0.04 + DS))[1] < 1e-4
    assert near_cover([rs.snap_to_cover_lines((-0.23, 0.10), L, 0.04, D38)])[0] < 1e-4
    assert rs.snap_to_cover_lines((-0.14, 0.10), L, 0.04, D38) == (-0.14, 0.10)
    assert rs.snap_to_cover_lines((0.2, 0.3), L, 0.04, D38) is None


def test_two_point_rectangle_follows_leaning_faces():
    rect = [(-0.245, -0.49), (-0.045, -0.49), (-0.045, 0.49), (-0.245, 0.49)]
    assert max(near_cover(rs.fit_stirrup_to_cover(rect, False, L, 0.04, D38, by_corner=True))) < 1e-4


def test_inner_stirrup_stays():
    inner = [(-0.18, -0.1), (-0.11, -0.1), (-0.11, 0.3), (-0.18, 0.3)]
    assert rs.fit_stirrup_to_cover(inner, False, L, 0.04, D38) == inner


def test_fit_design():
    d = drawn()
    new, stirrups, bars = rs.fit_design_to_cover(d, L, 0.04, lambda k: D38, lambda k: 0.019)
    assert stirrups == 2 and bars == 4
    assert max(near_cover(new["stirrups"][0][1])) < 1e-4
    u = new["stirrups"][1][1]
    assert max(near_cover(u)) < 1e-4 and abs(u[0][0] + 0.15) < 0.002  # its free ends kept along the face
    # each bar touches the inner face of a stirrup
    faces = rs.cover_lines(L, 0.04 + DS + RB)
    assert all(min(rs._line_dist(b, f) for f in faces) < 1e-4 for b in new["bars"])
    assert new["ties"][0][1] == new["bars"][0][:2] and new["bars"][0][1] == 0.336
    assert d["bars"][0][0] == -0.2321  # the drawing given is untouched
    again, stirrups, bars = rs.fit_design_to_cover(new, L, 0.04, lambda k: D38, lambda k: 0.019)
    assert (stirrups, bars) == (0, 0)


def test_rectangular_design_already_fitted_stays():
    d = rs.auto_design(0.30, 0.50, 0.04, D38, [(8, D58)])
    sec = [(-0.15, -0.25), (0.15, -0.25), (0.15, 0.25), (-0.15, 0.25)]
    new, stirrups, bars = rs.fit_design_to_cover(d, sec, 0.04, lambda k: D38, lambda k: 0.019)
    assert (stirrups, bars) == (0, 0) and new["bars"] == d["bars"]


def test_shared_sides():
    a = [(0, 0), (1, 0), (1, 1), (0, 1)]
    b = [(0.5, 0), (1, 0), (1, 2), (0.5, 2)]
    got = rs.shared_sides(b, False, a, False, 0.004)
    assert sorted(round(math.hypot(q[0] - p[0], q[1] - p[1]), 3) for p, q in got) == [0.5, 1.0]
