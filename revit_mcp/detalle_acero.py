# -*- coding: utf-8 -*-
"""Detail items of bars (2026-11-29, the user): two line-based families
drawn point to point at any angle, a filled region the bar's diameter
thick (as the project's "FS_ACERO RECTO"):

- FS_ACERO DOBLEZ: a bend at both ends to the same side (a U).
- FS_ACERO DIAGONAL: a bend at each end to opposite sides (the crank of a
  bar drawn on a slope: up at its start, down at its end).

Type parameter "Diámetro de barra" (one type per diameter); instance
parameters "Pata inicio" / "Pata fin" (the bends' length). Every edge of
the region is locked to a reference plane, so it follows the line, the
diameter and the legs."""
import os

from Autodesk.Revit import DB
from System.Collections.Generic import List

FT = 0.3048
TEMPLATE = u"Elemento de detalle métrico basado en línea.rft"
DIAMETERS = [(u'Ø6mm', 6.0), (u'Ø8mm', 8.0), (u'Ø3/8"', 9.5), (u'Ø12mm', 12.0), (u'Ø1/2"', 12.7),
             (u'Ø5/8"', 15.9), (u'Ø3/4"', 19.1), (u'Ø1"', 25.4)]
LEG_M = 0.15
U_SHAPE, Z_SHAPE = u"doblez", u"diagonal"
NAMES = {U_SHAPE: u"FS_ACERO DOBLEZ", Z_SHAPE: u"FS_ACERO DIAGONAL"}


def _ft(m):
    return m / FT


def _plane(fd, view, name, a, b):
    """A reference plane through a - b (feet, in the view)."""
    rp = fd.FamilyCreate.NewReferencePlane(a, b, DB.XYZ.BasisZ, view)
    rp.Name = name
    return rp


def _length_type():
    try:
        return DB.SpecTypeId.Length
    except Exception:
        return DB.ParameterType.Length


def _add_param(fm, name, instance):
    for p in fm.Parameters:
        if p.Definition.Name == name:
            return p
    try:
        return fm.AddParameter(name, DB.GroupTypeId.Geometry, _length_type(), instance)
    except Exception:
        return fm.AddParameter(name, DB.BuiltInParameterGroup.PG_GEOMETRY, _length_type(), instance)


def _dim(fd, view, ref_a, ref_b, at_a, at_b, label=None):
    ra = DB.ReferenceArray()
    ra.Append(ref_a)
    ra.Append(ref_b)
    d = fd.FamilyCreate.NewDimension(view, DB.Line.CreateBound(at_a, at_b), ra)
    if label is not None:
        d.FamilyLabel = label
    return d


def _find_plane(fd, names):
    for rp in DB.FilteredElementCollector(fd).OfClass(DB.ReferencePlane):
        if rp.Name in names:
            return rp
    return None


def build(app, shape, folder):
    """The family `shape` (U_SHAPE / Z_SHAPE) built from the line-based
    detail template and saved in `folder`. Returns the .rfa path."""
    family_name = NAMES[shape]
    template = os.path.join(app.FamilyTemplatePath, TEMPLATE)
    fd = app.NewFamilyDocument(template)
    fm = fd.FamilyManager
    view = [v for v in DB.FilteredElementCollector(fd).OfClass(DB.View) if not v.IsTemplate
            and v.ViewType in (DB.ViewType.FloorPlan, DB.ViewType.DraftingView, DB.ViewType.Detail)][0]
    L = _ft(1.0)  # the template's default line length is changed below: our planes follow it
    t = DB.Transaction(fd, u"familia")
    t.Start()
    try:
        left = _find_plane(fd, (u"Izquierda", u"Left"))
        right = _find_plane(fd, (u"Derecha", u"Right"))
        center = _find_plane(fd, (u"Centro (Frontal/Posterior)", u"Center (Front/Back)"))
        L = right.BubbleEnd.X if abs(right.BubbleEnd.X) > 1e-6 else right.FreeEnd.X
        p_d = _add_param(fm, u"Diámetro de barra", False)
        p_0 = _add_param(fm, u"Pata inicio", True)
        p_1 = _add_param(fm, u"Pata fin", True)
        d, a0, a1 = _ft(0.0127), _ft(LEG_M), _ft(LEG_M)
        # the start leg always to the bar's right side; the end leg the same
        # side (U) or the other (Z: drawn from its top down, the top bend goes
        # left and the bottom one right - the user's sketch)
        # (2026-11-29, the user: FS_ACERO DIAGONAL with both bends to the same side too)
        up1 = -1.0
        shape = U_SHAPE if shape == Z_SHAPE else shape  # the same outline; the name stays its own
        # planes: the bar's other face, the legs' inner faces and their tips
        y_bot = _plane(fd, view, u"Cara barra", DB.XYZ(-1, -d, 0), DB.XYZ(L + 1, -d, 0))
        x_in0 = _plane(fd, view, u"Pata inicio cara", DB.XYZ(d, 1, 0), DB.XYZ(d, -1, 0))
        x_in1 = _plane(fd, view, u"Pata fin cara", DB.XYZ(L - d, 1, 0), DB.XYZ(L - d, -1, 0))
        y_tip0 = _plane(fd, view, u"Pata inicio punta", DB.XYZ(-1, -a0, 0), DB.XYZ(L + 1, -a0, 0))
        y_tip1 = _plane(fd, view, u"Pata fin punta", DB.XYZ(-1, up1 * a1, 0), DB.XYZ(L + 1, up1 * a1, 0))
        fd.Regenerate()
        # their dimensions, labelled
        _dim(fd, view, center.GetReference(), y_bot.GetReference(), DB.XYZ(L / 2, 0, 0), DB.XYZ(L / 2, -d, 0), p_d)
        _dim(fd, view, left.GetReference(), x_in0.GetReference(), DB.XYZ(0, 0.3, 0), DB.XYZ(d, 0.3, 0), p_d)
        _dim(fd, view, x_in1.GetReference(), right.GetReference(), DB.XYZ(L - d, 0.3, 0), DB.XYZ(L, 0.3, 0), p_d)
        _dim(fd, view, center.GetReference(), y_tip0.GetReference(), DB.XYZ(-0.3, 0, 0), DB.XYZ(-0.3, -a0, 0), p_0)
        _dim(fd, view, center.GetReference(), y_tip1.GetReference(), DB.XYZ(L + 0.3, 0, 0),
             DB.XYZ(L + 0.3, up1 * a1, 0), p_1)
        fd.Regenerate()
        # the bar's outline, each edge on its plane
        if shape == Z_SHAPE:
            pts = [(0, 0), (L - d, 0), (L - d, a1), (L, a1), (L, -d), (d, -d), (d, -a0), (0, -a0)]
            planes = [center, x_in1, y_tip1, right, y_bot, x_in0, y_tip0, left]
        else:
            pts = [(0, 0), (L, 0), (L, -a1), (L - d, -a1), (L - d, -d), (d, -d), (d, -a0), (0, -a0)]
            planes = [center, right, y_tip1, x_in1, y_bot, x_in0, y_tip0, left]
        loop = DB.CurveLoop()
        for k in range(len(pts)):
            a, b = pts[k], pts[(k + 1) % len(pts)]
            loop.Append(DB.Line.CreateBound(DB.XYZ(a[0], a[1], 0), DB.XYZ(b[0], b[1], 0)))
        rtypes = list(DB.FilteredElementCollector(fd).OfClass(DB.FilledRegionType))
        def _n(e):
            p = e.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
            return p.AsString() if p else u""
        solid = [r for r in rtypes if u"SÓLIDO" in _n(r).upper() or u"SOLID" in _n(r).upper()] or rtypes
        region = DB.FilledRegion.Create(fd, solid[0].Id, view.Id, List[DB.CurveLoop]([loop]))
        fd.Regenerate()
        # lock each edge (its sketch line) to its plane
        sketch_lines = [fd.GetElement(i) for i in region.GetDependentElements(DB.ElementClassFilter(DB.CurveElement))]
        locked = 0
        for k, plane in enumerate(planes):
            a, b = pts[k], pts[(k + 1) % len(pts)]
            mid = DB.XYZ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0, 0)
            line = min(sketch_lines, key=lambda c: c.GeometryCurve.Distance(mid))
            try:
                fd.FamilyCreate.NewAlignment(view, plane.GetReference(), line.GeometryCurve.Reference)
                locked += 1
            except Exception:
                pass
        # the types, one per diameter, and the legs' default
        for name, mm in DIAMETERS:
            ft = fm.NewType(name)
            fm.CurrentType = ft
            fm.Set(p_d, _ft(mm / 1000.0))
        fm.Set(p_0, _ft(LEG_M))
        fm.Set(p_1, _ft(LEG_M))
        t.Commit()
    except Exception:
        t.RollBack()
        fd.Close(False)
        raise
    path = os.path.join(folder, family_name + u".rfa")
    opts = DB.SaveAsOptions()
    opts.OverwriteExistingFile = True
    fd.SaveAs(path, opts)
    fd.Close(False)
    return path, locked


def load(doc, path):
    """The family loaded (overwriting its types)."""
    class _Opts(DB.IFamilyLoadOptions):
        def OnFamilyFound(self, familyInUse, overwriteParameterValues):
            overwriteParameterValues.Value = True
            return True

        def OnSharedFamilyFound(self, sharedFamily, familyInUse, source, overwriteParameterValues):
            overwriteParameterValues.Value = True
            return True
    t = DB.Transaction(doc, u"Cargar familia de acero")
    t.Start()
    try:
        ok = doc.LoadFamily(path, _Opts())
        t.Commit()
    except Exception:
        t.RollBack()
        raise
    return ok
