# -*- coding: utf-8 -*-
"""Loose bars of one element joined into Revit rebar sets.

Bars of the same type and the same shape, in a line and equally spaced,
become one set (Revit tags it "3 Ø5/8""), only when every bar stays where
it was (within GROUP_TOL_M). A pair whose hook bends the way the bars are
spaced can't be a Revit set: it is left loose."""
from Autodesk.Revit import DB
from Autodesk.Revit.DB.Structure import RebarLayoutRule, MultiplanarOption

FT = 0.3048
GROUP_TOL_M = 0.003


def _points(rebar, k=0):
    curves = list(rebar.GetCenterlineCurves(False, False, False, MultiplanarOption.IncludeAllMultiplanarCurves, k))
    if rebar.NumberOfBarPositions > 1:
        t = rebar.GetShapeDrivenAccessor().GetBarPositionTransform(k)
        curves = [c.CreateTransformed(t) for c in curves]
    return [c.GetEndPoint(0) for c in curves] + [curves[-1].GetEndPoint(1)]


def _signature(rebar):
    pts = _points(rebar)
    o = pts[0]
    return (rebar.GetTypeId().IntegerValue, rebar.GetHostId().IntegerValue,
            tuple((round((p - o).X * FT, 3), round((p - o).Y * FT, 3), round((p - o).Z * FT, 3)) for p in pts))


def _lines(rebars, tol=GROUP_TOL_M):
    """Runs of bars in a line, equally spaced within `tol` (largest found first)."""
    origin = dict((r.Id, _points(r)[0]) for r in rebars)
    used, out = set(), []
    for a in rebars:
        for b in rebars:
            if a.Id == b.Id or a.Id in used or b.Id in used:
                continue
            d = origin[b.Id] - origin[a.Id]
            if d.GetLength() < 1e-6:
                continue
            u = d.Normalize()
            line = []
            for r in rebars:
                if r.Id in used:
                    continue
                v = origin[r.Id] - origin[a.Id]
                if (v - u * v.DotProduct(u)).GetLength() * FT < GROUP_TOL_M:
                    line.append(r)
            line.sort(key=lambda r: (origin[r.Id] - origin[a.Id]).DotProduct(u))
            s = [(origin[r.Id] - origin[line[0].Id]).DotProduct(u) for r in line]
            gaps = [s[i + 1] - s[i] for i in range(len(s) - 1)]
            if len(line) >= 2 and (max(gaps) - min(gaps)) * FT < tol:
                out.append(line)
                used.update(r.Id for r in line)
    return out


def _merge(doc, line, tol=GROUP_TOL_M):
    """One set from the bars of `line`; None if a bar would move more than `tol`."""
    wanted = [_points(r) for r in line]
    n = len(line)
    for order in (list(range(n)), list(range(n))[::-1]):
        base = line[order[0]]
        want = [wanted[i] for i in order]
        length = (want[-1][0] - want[0][0]).GetLength()
        for side in (True, False):
            sub = DB.SubTransaction(doc)
            sub.Start()
            try:
                base.GetShapeDrivenAccessor().SetLayoutAsFixedNumber(n, length, side, True, True)
                doc.Regenerate()
                err = max(max(p.DistanceTo(q) for p, q in zip(_points(base, k), want[k])) for k in range(n))
                if err * FT < tol:
                    for r in line:
                        if r.Id != base.Id:
                            doc.Delete(r.Id)
                    sub.Commit()
                    return base
            except Exception:
                pass
            sub.RollBack()
    return None


def group_loose(doc, rebars, tol=GROUP_TOL_M):
    """Join the loose bars among `rebars` into sets. Returns the ids of
    the bars deleted (now positions of another bar's set). `tol`
    (2026-11-27, optional - Acero Viga passes 6 mm): how uneven the
    spacing may be, the bars evened out (columns keep the 3 mm)."""
    by = {}
    for r in rebars:
        if r is None or not r.IsValidObject or r.LayoutRule != RebarLayoutRule.Single or not r.IsRebarShapeDriven():
            continue
        by.setdefault(_signature(r), []).append(r)
    gone = set()
    for bars in by.values():
        if len(bars) < 2:
            continue
        for line in _lines(bars, tol):
            ids = [r.Id for r in line]
            base = _merge(doc, line, tol)
            if base is not None:
                gone.update(i for i in ids if i != base.Id)
    return gone


def merge_rows(doc, rebars, along_tol=0.05, height_tol=0.03, end_tol=0.006):
    """A row of bars as one set, the way Revit's "Cantidad" lays them
    (2026-12-15, the user - Acero Viga only): bars of the same type, host and
    number of segments, starting and ending at the same places along the
    beam (within `along_tol` m) and at about the same height, become one
    "Número fijo" set from the outer two - the middle ones go evenly between
    them, so a middle bar whose hook came a few mm off no longer stays
    loose. Returns the ids of the bars deleted."""
    import math
    info = []
    for r in rebars:
        if r is None or not r.IsValidObject or r.LayoutRule != RebarLayoutRule.Single or not r.IsRebarShapeDriven():
            continue
        curves = list(r.GetCenterlineCurves(False, False, False, MultiplanarOption.IncludeAllMultiplanarCurves, 0))
        main = max(curves, key=lambda c: c.Length)
        d = main.GetEndPoint(1) - main.GetEndPoint(0)
        if abs(d.Z) > 0.2 * d.GetLength():
            continue  # a sloped or vertical bar: left as it is
        d = DB.XYZ(d.X, d.Y, 0).Normalize()
        if d.X < -1e-6 or (abs(d.X) < 1e-6 and d.Y < 0):
            d = d.Negate()
        info.append(dict(r=r, id=r.Id, t=r.GetTypeId(), h=r.GetHostId(), d=d, n=len(curves), a=main.GetEndPoint(0), b=main.GetEndPoint(1),
                         z=(main.GetEndPoint(0).Z + main.GetEndPoint(1).Z) / 2.0))
    used, gone = set(), set()
    for i, x in enumerate(info):
        if x["id"] in used or x["id"] in gone:
            continue
        lo_x = sorted([x["a"].DotProduct(x["d"]), x["b"].DotProduct(x["d"])])
        row = [x]
        for y in info[i + 1:]:
            if (y["id"] in used or y["id"] in gone or y["t"] != x["t"] or y["n"] != x["n"]
                    or y["h"] != x["h"] or abs(y["d"].DotProduct(x["d"])) < 0.999
                    or abs(y["z"] - x["z"]) * FT > height_tol):
                continue
            lo_y = sorted([y["a"].DotProduct(x["d"]), y["b"].DotProduct(x["d"])])
            if abs(lo_y[0] - lo_x[0]) * FT < along_tol and abs(lo_y[1] - lo_x[1]) * FT < along_tol:
                row.append(y)
        if len(row) < 3:
            continue  # two bars: group_loose already makes them one set
        u = DB.XYZ(-x["d"].Y, x["d"].X, 0)
        row.sort(key=lambda e: e["a"].DotProduct(u))
        first, last = row[0], row[-1]
        width = (last["a"] - first["a"]).DotProduct(u)
        n = len(row)
        if abs(width) * FT < 0.01:
            continue
        target = _points(last["r"])[0]
        done = False
        for base in (first, last):
            want = _points((last if base is first else first)["r"])[0]
            for side in (True, False):
                sub = DB.SubTransaction(doc)
                sub.Start()
                try:
                    base["r"].GetShapeDrivenAccessor().SetLayoutAsFixedNumber(n, abs(width), side, True, True)
                    doc.Regenerate()
                    far = _points(base["r"], n - 1)[0]
                    off = far - want
                    if math.hypot(off.DotProduct(u), off.DotProduct(x["d"])) * FT < end_tol:
                        for e in row:
                            if e["id"] != base["id"]:
                                gone.add(e["id"])
                                doc.Delete(e["id"])
                        sub.Commit()
                        done = True
                        break
                except Exception:
                    pass
                sub.RollBack()
            if done:
                break
        if done:
            used.update(e["id"] for e in row)
    return gone
