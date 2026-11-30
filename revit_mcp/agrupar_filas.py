# -*- coding: utf-8 -*-
"""Rows of longitudinal bars of a beam made one Revit set (2026-11-30, the
user): bars of the same type, parallel and side by side (within 3 cm of
the row's plane, lengths within 25 cm - a sloped beam's bars differ a few
cm) take the shape of the row's reference bar (the one already a set, else
the first) and become one "Número fijo" set at their positions across.
The bars that differed take the reference's length and height there."""
from Autodesk.Revit import DB
from Autodesk.Revit.DB.Structure import RebarStyle

FT = 0.3048
ROW_TOL_M = 0.03
LENGTH_TOL_M = 0.25
POS_TOL_M = 0.006


def _points(rebar, k=0):
    from Autodesk.Revit.DB.Structure import MultiplanarOption
    curves = list(rebar.GetCenterlineCurves(False, False, False, MultiplanarOption.IncludeAllMultiplanarCurves, k))
    if rebar.NumberOfBarPositions > 1:
        t = rebar.GetShapeDrivenAccessor().GetBarPositionTransform(k)
        curves = [c.CreateTransformed(t) for c in curves]
    return [c.GetEndPoint(0) for c in curves] + [curves[-1].GetEndPoint(1)]


def _length(r):
    return r.get_Parameter(DB.BuiltInParameter.REBAR_ELEM_LENGTH).AsDouble() * FT


def longitudinal(doc, host):
    data = DB.Structure.RebarHostData.GetRebarHostData(host)
    if data is None:
        return []
    return [r for r in data.GetRebarsInHost() if r.IsRebarShapeDriven()
            and doc.GetElement(r.GetShapeId()).RebarStyle == RebarStyle.Standard]


def rows(doc, host):
    """The rows of a host's bars that hold more than one element."""
    out = []
    for r in longitudinal(doc, host):
        n = r.GetShapeDrivenAccessor().Normal
        p = _points(r)[0]
        L = _length(r)
        segs = len(_points(r))
        for row in out:
            q = row["r"][0]
            if q.GetTypeId() != r.GetTypeId() or abs(abs(n.DotProduct(row["n"])) - 1.0) > 1e-6:
                continue
            off = p - row["p"]
            perp = (off - row["n"] * off.DotProduct(row["n"])).GetLength() * FT
            if perp < ROW_TOL_M and abs(L - row["L"]) < LENGTH_TOL_M and segs == row["segs"]:
                row["r"].append(r)
                break
        else:
            out.append({"r": [r], "n": n, "p": p, "L": L, "segs": segs})
    return [row for row in out if len(row["r"]) > 1]


def merge(doc, row):
    """The row as one fixed-number set. Returns its count, 0 if it can't."""
    n, o = row["n"], row["p"]
    want = sorted(set(round((_points(r, k)[0] - o).DotProduct(n) * FT, 3)
                      for r in row["r"] for k in range(r.NumberOfBarPositions)))
    count = len(want)
    length = (want[-1] - want[0]) / FT
    for ref in sorted(row["r"], key=lambda r: -r.NumberOfBarPositions):
        for side in (True, False):
            sub = DB.SubTransaction(doc)
            sub.Start()
            try:
                ref.GetShapeDrivenAccessor().SetLayoutAsFixedNumber(count, length, side, True, True)
                doc.Regenerate()
                got = sorted(round((_points(ref, k)[0] - o).DotProduct(n) * FT, 3) for k in range(count))
                if max(abs(a - b) for a, b in zip(got, want)) < POS_TOL_M:
                    for r in row["r"]:
                        if r.Id != ref.Id:
                            doc.Delete(r.Id)
                    sub.Commit()
                    return count
            except Exception:
                pass
            sub.RollBack()
    return 0


def run(doc, hosts):
    """(rows merged, rows that could not) over `hosts` (inside a Transaction)."""
    done = failed = 0
    for h in hosts:
        for row in rows(doc, h):
            if merge(doc, row):
                done += 1
            else:
                failed += 1
    return done, failed
