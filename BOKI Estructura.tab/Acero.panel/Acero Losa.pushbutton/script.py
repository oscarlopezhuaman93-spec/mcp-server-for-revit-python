# -*- coding: utf-8 -*-
"""Acero de losas macizas y aligeradas. Maciza: malla inferior corrida
(empalmada como las vigas), bastones superiores desde la cara de cada apoyo
(o malla superior), ganchos en los bordes. Aligerada: viguetas con su
acero inferior corrido y bastones (Ln/4 extremos, Ln/3 interiores),
temperatura y los ladrillos de techo de la familia del proyecto. Planta y
dos cortes movibles."""

__title__ = "Acero\nLosa"
__author__ = "Revit MCP"

import math
import os
import sys

SCRIPT_DIR = os.path.dirname(__file__)
EXT_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", ".."))
REVIT_MCP_DIR = os.path.join(EXT_ROOT, "revit_mcp")
if REVIT_MCP_DIR not in sys.path:
    sys.path.append(REVIT_MCP_DIR)

import selection_hosts
import formwork_params as fw_params
import losa_spec as rs  # Acero Losa: its own rules (2026-11-25)
import losa_rc as rc  # Acero Losa: its own rules (2026-11-25)
import losa_rf as rf  # Acero Losa: its own rules (2026-11-25)
import slab_rebar as sr
import rebar_slabs as rsl
import roof_rebar as rr
import roof_model as rm
import rebar_views as rv
import utils as fw_utils

reload(fw_utils)
reload(fw_params)
reload(rs)
reload(rc)
reload(rf)
reload(sr)
reload(rsl)
reload(rr)
reload(rm)
reload(rv)

from pyrevit import revit, DB, forms, script
from Autodesk.Revit.Exceptions import OperationCanceledException
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
from System.Windows import TextWrapping
from System.Windows.Controls import ListBoxItem, TextBlock, Canvas
from System.Windows.Input import MouseButton
from System.Windows.Media import Color, SolidColorBrush
from System.Windows.Shapes import Ellipse

doc = revit.doc
FLOORS_BIC = DB.BuiltInCategory.OST_Floors
CONFIG_SECTION = "OLSTR_Acero_Losa"  # its own settings, not shared (2026-12-16)

def _own_settings():
    """(2026-12-16) This button's own settings section, never shared with
    another button (a switch turned off in one window turned it off in the
    others). The first time, the values set so far in the old shared
    section "OLSTR_Acero" are copied in, once."""
    try:
        own = script.get_config(CONFIG_SECTION)
        if own.get_option("migrado", u"") == u"1":
            return
        old = script.get_config("OLSTR_Acero")
        for key in ("splice_on", "splice_max", "splice_le", "splice_laps", "splice_active"):
            value = old.get_option(key, None)
            if value not in (None, u"") and not own.has_option(key):
                own.set_option(key, value)
        own.set_option("migrado", u"1")
        script.save_config()
    except Exception:
        pass


_own_settings()

BAR_KEYS = [k for k in rs.bar_diameter_keys() if 6 <= rs.BAR_DIAMETERS_MM[k] <= 25]
MM = rs.BAR_DIAMETERS_MM
FT = 0.3048
PLAN = u"planta"
COLORS = {(sr.INF, sr.X): (29, 158, 117), (sr.INF, sr.Y): (42, 111, 214),
          (sr.SUP, sr.X): (210, 60, 60), (sr.SUP, sr.Y): (240, 140, 20),
          (u"temp", sr.X): (150, 70, 200), (u"temp", sr.Y): (150, 70, 200)}  # temperatura: violeta, aparte
AUTO_TYPE = u"(automático)"
# each steel's "Tipo" combo and the diameter combo it follows (sr.group_of names)
TYPE_COMBOS = [(u"ix", "cbo_ix_t", "cbo_ix_d"), (u"iy", "cbo_iy_t", "cbo_iy_d"), (u"sx", "cbo_sx_t", "cbo_sx_d"),
               (u"sy", "cbo_sy_t", "cbo_sy_d"), (sr.INF, "cbo_vi_t", "cbo_vi_d"), (sr.SUP, "cbo_vs_t", "cbo_vs_d"),
               (u"temp", "cbo_t_t", "cbo_t_d")]
GROUP_NAMES = {u"ix": u"inferior X", u"iy": u"inferior Y", u"sx": u"superior X", u"sy": u"superior Y",
               sr.INF: u"inferior de vigueta", sr.SUP: u"bastones", u"temp": u"temperatura"}


def type_picker(settings, bar_types):
    """bar_type_for(key, face, axis) of the generation: the type chosen for
    that steel in the window when it has the diameter, else by diameter."""
    def pick(key, face=None, axis=None):
        name = (settings.get("types") or {}).get(sr.group_of(settings, face, axis)) if face else None
        bt = rc.named_bar_type(doc, name, key) if name else None
        return bt or bar_types.pick(key, u"LOSA")
    return pick
KINDS = [(sr.MACIZA, u"Maciza"), (sr.ALIGERADA, u"Aligerada")]
DIRS = [(None, u"Autom\u00e1tico (luz corta)"), (sr.X, u"X"), (sr.Y, u"Y")]
ENS = [(sr.ENS_NONE, u"Ninguno"), (sr.ENS_FULL, u"Corrido"), (sr.ENS_ALT, u"Alternado")]
BRICK = (196, 120, 80)
ROOF_MODES = [(rr.DOBLEZ, u"Doblez (pasa a la otra losa)"), (rr.CONTINUO, u"Continuo (alero a alero)"),
              (rr.ANCLADO, u"Anclado (gancho en la cumbrera)")]
MODES = [(sr.TOP_BASTONES, u"Bastones en apoyos"), (sr.TOP_MESH, u"Malla corrida"), (sr.TOP_NONE, u"Sin acero superior")]
ANCHORS = [(sr.ANCHOR_HOOK, u"Gancho 90"), (sr.ANCHOR_STRAIGHT, u"Recto")]
CUT_NAMES = {sr.X: u"1-1", sr.Y: u"2-2"}


def id_of(element_id):
    return fw_utils.element_id_value(element_id)


def brush(rgb, alpha=255):
    return SolidColorBrush(Color.FromArgb(alpha, rgb[0], rgb[1], rgb[2]))


def load_splice():
    """The splices of the Acero buttons (shared pyRevit settings): None
    when off, else {"max", "laps": {key: m}} of the diameters marked."""
    laps = dict((k, float(rs.e060_lap_cm(k))) for k in rs.bar_diameter_keys())
    on, max_m, active = True, rs.MAX_BAR_LENGTH, set()
    try:
        config = script.get_config(CONFIG_SECTION)
        on = (config.get_option("splice_on", u"1") or u"1") == u"1"
        max_m = float(config.get_option("splice_max", u"") or rs.MAX_BAR_LENGTH)
        for pair in (config.get_option("splice_laps", u"") or u"").split(u"|"):
            if u"=" in pair:
                key, cm = pair.split(u"=", 1)
                laps[rs.parse_diameter(key)] = float(cm)
        for key in (config.get_option("splice_active", u"") or u"").split(u"|"):
            if key.strip():
                active.add(rs.parse_diameter(key))
    except Exception:
        pass
    if not on:
        return None
    return {"max": max_m, "laps": dict((k, laps[k] / 100.0) for k in active if k in laps)}


class _FloorFilter(ISelectionFilter):
    def AllowElement(self, element):
        return isinstance(element, DB.Floor)

    def AllowReference(self, reference, point):
        return False


class State(object):
    def __init__(self):
        self.picked_ids = []
        self.active = None
        self.settings = {}  # floor id -> settings being edited


class LosaWindow(forms.WPFWindow):
    def __init__(self, xaml_file_path, state, models=None):
        forms.WPFWindow.__init__(self, xaml_file_path)
        try:
            import boki_brand  # BOKI ESTRUCTURAS and the seal in the header
            boki_brand.apply(self)
        except Exception:
            pass
        self.state = state
        self.action = None
        self.model = None
        self._models = models if models is not None else {}
        self.splice = load_splice()
        self.navs = {PLAN: rv.Nav2D(), sr.X: rv.Nav2D(), sr.Y: rv.Nav2D()}
        self._fitted, self._frames = {}, {}
        self._plan, self._warnings = {}, []
        self._drag_cut = None
        self._filling = True
        for name in ("ix", "iy", "sx", "sy"):
            getattr(self, "cbo_{}_d".format(name)).ItemsSource = BAR_KEYS
        self.cbo_mode.ItemsSource = [n for _, n in MODES]
        self.cbo_anchor.ItemsSource = [n for _, n in ANCHORS]
        self.cbo_kind.ItemsSource = [n for _, n in KINDS]
        self.cbo_roof_inf.ItemsSource = [n for _, n in ROOF_MODES]
        self.cbo_roof_sup.ItemsSource = [n for _, n in ROOF_MODES]
        self._partners = {}
        self._roofs = {}
        self._roof_plan = None
        self.cbo_dir.ItemsSource = [n for _, n in DIRS]
        self.cbo_ens.ItemsSource = [n for _, n in ENS]
        for name in ("vi", "vs", "t"):
            getattr(self, "cbo_{}_d".format(name)).ItemsSource = BAR_KEYS
        self.bricks = rsl.brick_types(doc)  # as the Properties palette lists them
        self.cbo_brick.ItemsSource = sorted(rsl.brick_types(doc, with_cuts=False))
        self._rib = None
        self._filling = False
        if self.splice is None:
            self.txt_splice.Text = u"Empalmes: desactivados (barras enteras), como en Acero Viga."
        else:
            self.txt_splice.Text = (u"Empalmes (los de Acero Viga): barras de más de {:.2f} m se empalman; "
                                    u"inferiores desde la cara del apoyo en el cuarto extremo (L/4), superiores en el "
                                    u"tercio central. Diámetros: {}.".format(
                                        self.splice["max"],
                                        u", ".join(u"{} {:.2f} m".format(k, v) for k, v in sorted(self.splice["laps"].items()))
                                        or u"ninguno marcado"))
        for i in state.picked_ids:
            e = doc.GetElement(DB.ElementId(i))
            item = ListBoxItem()
            label = TextBlock()
            label.Text = u"{}  (id {})".format(doc.GetElement(e.GetTypeId()).get_Parameter(
                DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString(), i)
            label.TextWrapping = TextWrapping.Wrap
            label.MaxWidth = 300
            item.Content = label
            item.Tag = i
            self.list_elements.Items.Add(item)
        n = len(state.picked_ids)
        self.txt_picked.Text = u"{} losa(s) seleccionada(s).".format(n) if n else u"No hay losas seleccionadas."
        if n:
            active = state.active if state.active in state.picked_ids else state.picked_ids[0]
            for item in self.list_elements.Items:
                if item.Tag == active:
                    self.list_elements.SelectedItem = item

    # -- slab and form -----------------------------------------------------------
    def element_selected(self, sender, args):
        item = self.list_elements.SelectedItem
        if item is None:
            return
        self.state.active = item.Tag
        if item.Tag not in self._models:
            self.txt_status.Text = u"Leyendo la losa y sus apoyos..."
            self._models[item.Tag] = rsl.SlabModel(doc.GetElement(DB.ElementId(item.Tag)))
        self.model = self._models[item.Tag]
        if item.Tag not in self.state.settings:
            st = rsl.read_settings(self.model.element)
            p = self.model.element.LookupParameter(rsl.PARAM)
            if not (p is not None and (p.AsString() or u"").strip()):
                # first time: the kind from its type name, the brick that fits its depth
                name = doc.GetElement(self.model.element.GetTypeId()).get_Parameter(
                    DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString().upper()
                st["kind"] = sr.ALIGERADA if u"ALIGERAD" in name else sr.MACIZA
                st["alig"] = {"brick": rsl.default_brick(self.bricks, self.model.thickness), "place": True}
            self.state.settings[item.Tag] = st
        st = self._settings()
        existing = self.__dict__.setdefault("_existing", {})
        if item.Tag not in existing:  # what it already has (generated before)
            floor = self.model.element
            bars = 0
            data = DB.Structure.RebarHostData.GetRebarHostData(floor)
            if data is not None:
                bars = sum(r.Quantity for r in data.GetRebarsInHost())
            tag = rsl.BRICK_TAG + str(item.Tag)
            bricks = len([e for e in DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_GenericModel)
                          .WhereElementIsNotElementType()
                          if (e.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS).AsString() or u"") == tag])
            existing[item.Tag] = (bars, bricks)
        if item.Tag not in self._partners:
            other = None
            if self.model.sloped:
                try:
                    other = rm.partner(self.model.element)
                except Exception:
                    other = None
            self._partners[item.Tag] = id_of(other.Id) if other is not None else None
        if not st.get("cuts"):
            st["cuts"] = sr.default_cuts(self.model.frame_slab())
        for nav in self.navs.values():
            nav.reset()
        self._fill_form()
        self.redraw()

    def _settings(self):
        return self.state.settings.get(self.state.active)

    def _fill_form(self):
        self._filling = True
        st = self._settings()
        self.txt_cover.Text = u"{:g}".format(float(st.get("cover") or 2.0))
        self.txt_thick.Text = u"{:.2f} m".format(self.model.thickness)
        self.chk_inf.IsChecked = bool(st[sr.INF].get("on", True))
        self.chk_sup.IsChecked = bool(st[sr.SUP].get("on", True))
        for name, face, axis in (("ix", sr.INF, sr.X), ("iy", sr.INF, sr.Y), ("sx", sr.SUP, sr.X), ("sy", sr.SUP, sr.Y)):
            getattr(self, "cbo_{}_d".format(name)).SelectedItem = st[face][axis]["d"]
            getattr(self, "txt_{}_s".format(name)).Text = u"{:g}".format(float(st[face][axis]["s"]))
        self.cbo_mode.SelectedItem = dict(MODES).get(st[sr.SUP].get("mode"), MODES[0][1])
        self.txt_frac.Text = u"{:g}".format(round(1.0 / float(st[sr.SUP].get("frac") or 1.0 / 3.0), 2))
        self.cbo_anchor.SelectedItem = dict(ANCHORS).get(st.get("anchor"), ANCHORS[0][1])
        self.txt_leg.Text = u"" if st.get("leg") is None else u"{:g}".format(float(st["leg"]))
        kind = st.get("kind") or sr.MACIZA
        self.cbo_kind.SelectedItem = dict(KINDS)[kind]
        rb_ = sr.ribbed(st)
        self.cbo_dir.SelectedItem = dict(DIRS).get(rb_["dir"], DIRS[0][1])
        self.txt_vb.Text = u"{:g}".format(rb_["b"])
        self.txt_vs.Text = u"{:g}".format(rb_["s"])
        self.cbo_brick.SelectedItem = rb_.get("brick")
        self.chk_brick.IsChecked = bool(rb_.get("place", True))
        self.chk_cut.IsChecked = bool(rb_.get("cut", True))
        if self.model.sloped:  # a sloped slab: its turn from the slope (0 = down it)
            self.txt_angle.Text = u"{:g}".format(rsl.slope_turn(st))
        else:
            self.txt_angle.Text = u"" if rb_.get("angle") is None else u"{:g}".format(float(rb_["angle"]))
        self.txt_start.Text = u"{:g}".format(float(rb_.get("start") or 0.0))
        self.cbo_ens.SelectedItem = dict(ENS).get(rb_["ens"]["mode"], ENS[0][1])
        self.txt_ens.Text = u"{:g}".format(float(rb_["ens"]["len"]))
        self.cbo_vi_d.SelectedItem = rb_["inf"]["d"]
        self.cbo_vs_d.SelectedItem = rb_["sup"]["d"]
        self.txt_vend.Text = u"{:g}".format(round(1.0 / rb_["sup"]["end_frac"], 2))
        self.txt_vint.Text = u"{:g}".format(round(1.0 / rb_["sup"]["frac"], 2))
        self.chk_temp.IsChecked = bool(rb_["temp"].get("on", True))
        self.cbo_t_d.SelectedItem = rb_["temp"]["d"]
        self.txt_t_s.Text = u"{:g}".format(float(rb_["temp"]["s"]))
        roof = rr.read_roof(st.get("roof"))
        self.chk_roof.IsChecked = bool(st.get("roof_on", True))
        self.cbo_roof_inf.SelectedItem = dict(ROOF_MODES).get(roof["inf"]["mode"])
        self.cbo_roof_sup.SelectedItem = dict(ROOF_MODES).get(roof["sup"]["mode"])
        self._fill_types()
        self._show_kind(kind)
        self._filling = False

    def _fill_types(self):
        """Each steel's "Tipo" list: the project's bar types of its diameter,
        first "(automático)"; keeps the choice while the diameter fits."""
        st = self._settings()
        types = st.setdefault("types", {})
        cache = self.__dict__.setdefault("_type_names", {})
        was = self._filling
        self._filling = True
        for group, combo_name, d_name in TYPE_COMBOS:
            key = getattr(self, d_name).SelectedItem
            if key not in cache:
                cache[key] = rc.bar_type_names(doc, key) if key else []
            names = [AUTO_TYPE] + cache[key]
            combo = getattr(self, combo_name)
            combo.ItemsSource = names
            chosen = types.get(group)
            if chosen not in names:
                types.pop(group, None)
                chosen = AUTO_TYPE
            combo.SelectedItem = chosen
        self._filling = was

    def _partner(self):
        return self._partners.get(self.state.active)

    def _roof_on(self):
        st = self._settings()
        return bool(st and st.get("kind") == sr.ALIGERADA and self._partner() and st.get("roof_on", True))

    def _roof(self):
        """The two-way roof of the active slab and its partner (cached)."""
        a, b = self.state.active, self._partner()
        key = tuple(sorted((a, b)))
        if key not in self._roofs:
            for i in (a, b):
                if i not in self._models:
                    self._models[i] = rsl.SlabModel(doc.GetElement(DB.ElementId(i)))
            self._roofs[key] = rm.RoofModel(self._models[a].element, self._models[b].element,
                                            {a: self._models[a], b: self._models[b]})
        return self._roofs[key]

    def _roof_view(self):
        """Every other slab of the run in the active slab's plan frame -
        the picked ones and the slab across each ridge, laid out as 'solo
        ladrillos' places them (brick_layouts: one logic): each one's outline,
        supports, bricks and vigueta direction; every roof's ridge (and
        whether a ridge beam lies on it); the active roof's bricks in its
        frame (the vigueta cut). None when the run is only this flat slab."""
        st = self._settings()
        if not st or st.get("kind") != sr.ALIGERADA:
            return None
        cache = self.__dict__.setdefault("_roof_views", {})
        key = (self.state.active, tuple(self.state.picked_ids), repr(sorted((sr.ribbed(st) or {}).items())),
               round(self.model.angle, 3))
        if key in cache:
            return cache[key]
        m = self.model
        layouts, _ = brick_layouts(self.state, self._models, self.bricks)
        others = [lay for lay in layouts if lay[0] != self.state.active]
        pid = self._partner() if self._roof_on() else None
        if not others:
            cache[key] = None
            return None

        def to_here(model, p):  # a point of `model`'s plan (local m) to the active slab's
            q = m.f.local(model.f.world(p[0], p[1], 0.0))
            return (q[0], q[1])

        def brick_quads(model, rib):
            out = []
            for bk in (rib or {}).get("bricks", []):
                corners = [(bk["s0"], bk["t0"]), (bk["s1"], bk["t0"]), (bk["s1"], bk["t1"]), (bk["s0"], bk["t1"])]
                if rib["axis"] == sr.Y:
                    corners = [(t, s_) for s_, t in corners]
                out.append([to_here(model, model.from_frame(x, y)) for x, y in corners])
            return out

        def direction(model, rib):
            u = model.from_frame(1.0, 0.0) if rib["axis"] == sr.X else model.from_frame(0.0, 1.0)
            a, b = to_here(model, model.from_frame(0.0, 0.0)), to_here(model, u)
            return (b[0] - a[0], b[1] - a[1])

        def ridge_of(a, b):  # (a, b, ridge beam?) of the roof of slabs a and b, in this plan
            pair = tuple(sorted((a, b)))
            if pair not in self._roofs:
                fa, fb = (doc.GetElement(DB.ElementId(i)) for i in pair)
                self._roofs[pair] = rm.RoofModel(fa, fb, {pair[0]: self._models[pair[0]], pair[1]: self._models[pair[1]]})
            roof = self._roofs[pair]
            ts = [roof.to_frame(*rm.RoofModel._local_to_world(self._models[i], p))[1]
                  for i in pair for tri in self._models[i].slab_tris for p in tri]
            r0, r1 = roof.to_world(0.0, min(ts)), roof.to_world(0.0, max(ts))
            ends = [m.f.local(DB.XYZ(x / FT, y / FT, 0.0))[:2] for x, y in (r0, r1)]
            beam = False
            try:
                beam = any(lo <= 0.0 <= hi for lo, hi in
                           sr.line_intervals(roof.support_tris, sr.X, (min(ts) + max(ts)) / 2.0))
            except Exception:
                pass
            return ends[0], ends[1], beam

        ridges, seen = [], set()
        for lay in layouts:
            j = partner_of(lay[0])
            if j is not None and j in self._models and tuple(sorted((lay[0], j))) not in seen:
                seen.add(tuple(sorted((lay[0], j))))
                try:
                    ridges.append(ridge_of(lay[0], j))
                except Exception:
                    pass
        roof = self._roof() if pid else None

        def roof_bricks(model, rib):  # (s0, s1, t0, t1) in the roof's frame (s down the slopes, t along the ridge)
            out = []
            for bk in (rib or {}).get("bricks", []):
                corners = [(bk["s0"], bk["t0"]), (bk["s1"], bk["t0"]), (bk["s1"], bk["t1"]), (bk["s0"], bk["t1"])]
                if rib["axis"] == sr.Y:
                    corners = [(t, s_) for s_, t in corners]
                pts = [roof.to_frame(*rm.RoofModel._local_to_world(model, model.from_frame(x, y)))
                       for x, y in corners]
                out.append((min(p[0] for p in pts), max(p[0] for p in pts),
                            min(p[1] for p in pts), max(p[1] for p in pts)))
            return out

        slabs = []
        picked = set(self.state.picked_ids)
        for i, pm, pst, lib, prib in others:
            if i not in picked:  # not picked: drawn for its ridge and supports, no bricks (none placed there)
                prib = dict(prib or {}, bricks=[])
            slabs.append({
                "id": i,
                "tris": [[to_here(pm, p) for p in tri] for tri in pm.slab_tris],
                "supports": [([to_here(pm, p) for p in tri], s["label"]) for s in pm.supports for tri in s["tris"]],
                "bricks": brick_quads(pm, prib),
                "dir": direction(pm, prib) if prib and prib.get("bricks") is not None else None,
                "n_bricks": len((prib or {}).get("bricks", [])),
            })
        partner_layout = next((lay for lay in others if lay[0] == pid and pid in picked), None)
        view = {
            "slabs": slabs,
            "ridges": ridges,
            "roof_bricks": (roof_bricks(m, getattr(self, "_rib", None)) + roof_bricks(partner_layout[1], partner_layout[4])
                            if (roof is not None and partner_layout) else []),
        }
        cache[key] = view
        return view

    def _show_kind(self, kind):
        from System.Windows import Visibility
        self.panel_maciza.Visibility = Visibility.Visible if kind == sr.MACIZA else Visibility.Collapsed
        self.panel_alig.Visibility = Visibility.Visible if kind == sr.ALIGERADA else Visibility.Collapsed
        self.txt_bricks_kind.Text = u"" if kind == sr.ALIGERADA else \
            u"Esta losa est\u00e1 como Maciza: elige 'Aligerada' en la pesta\u00f1a Acero para sus ladrillos."
        self.button_bricks.IsEnabled = kind == sr.ALIGERADA
        partner = self._partner() if hasattr(self, "_partners") else None
        self.panel_roof.Visibility = Visibility.Visible if (kind == sr.ALIGERADA and partner) else Visibility.Collapsed
        if partner:
            self.txt_roof.Text = u"Techo a dos aguas con la losa {} (cumbrera entre las dos).".format(partner)

    @staticmethod
    def _num(text, default):
        try:
            return float((text or u"").replace(u",", u"."))
        except ValueError:
            return default

    def form_changed(self, sender, args):
        if self._filling or self._settings() is None:
            return
        st = self._settings()
        st["cover"] = max(1.0, self._num(self.txt_cover.Text, st.get("cover") or 2.0))
        st[sr.INF]["on"] = bool(self.chk_inf.IsChecked)
        st[sr.SUP]["on"] = bool(self.chk_sup.IsChecked)
        for name, face, axis in (("ix", sr.INF, sr.X), ("iy", sr.INF, sr.Y), ("sx", sr.SUP, sr.X), ("sy", sr.SUP, sr.Y)):
            st[face][axis]["d"] = getattr(self, "cbo_{}_d".format(name)).SelectedItem or st[face][axis]["d"]
            st[face][axis]["s"] = max(0.05, self._num(getattr(self, "txt_{}_s".format(name)).Text, st[face][axis]["s"]))
        mode = [k for k, n in MODES if n == self.cbo_mode.SelectedItem]
        st[sr.SUP]["mode"] = mode[0] if mode else sr.TOP_BASTONES
        st[sr.SUP]["frac"] = 1.0 / max(1.5, self._num(self.txt_frac.Text, 3.0))
        anchor = [k for k, n in ANCHORS if n == self.cbo_anchor.SelectedItem]
        st["anchor"] = anchor[0] if anchor else sr.ANCHOR_HOOK
        leg = (self.txt_leg.Text or u"").strip()
        st["leg"] = max(0.0, self._num(leg, 0.15)) if leg else None
        kind = [k for k, n in KINDS if n == self.cbo_kind.SelectedItem]
        st["kind"] = kind[0] if kind else sr.MACIZA
        a = st.setdefault("alig", {})
        d = [k for k, n in DIRS if n == self.cbo_dir.SelectedItem]
        a["dir"] = d[0] if d else None
        a["b"] = max(0.05, self._num(self.txt_vb.Text, 0.10))
        a["s"] = max(a["b"] + 0.10, self._num(self.txt_vs.Text, 0.40))
        a["brick"] = self.cbo_brick.SelectedItem
        a["place"] = bool(self.chk_brick.IsChecked)
        a["cut"] = bool(self.chk_cut.IsChecked)
        typed = (self._num(self.txt_angle.Text, 0.0) % 180.0) if (self.txt_angle.Text or u"").strip() else None
        if self.model.sloped:
            a["rel"] = typed  # from its slope (0 = down it)
        else:
            a["angle"] = typed
        a["start"] = max(0.0, self._num(self.txt_start.Text, 0.0))
        e = [k for k, n in ENS if n == self.cbo_ens.SelectedItem]
        a["ens"] = {"mode": e[0] if e else sr.ENS_NONE, "len": max(0.0, self._num(self.txt_ens.Text, 0.25))}
        a["inf"] = {"d": self.cbo_vi_d.SelectedItem or u'1/2"'}
        a["sup"] = {"d": self.cbo_vs_d.SelectedItem or u'1/2"',
                    "end_frac": 1.0 / max(1.5, self._num(self.txt_vend.Text, 4.0)),
                    "frac": 1.0 / max(1.5, self._num(self.txt_vint.Text, 3.0))}
        a["temp"] = {"on": bool(self.chk_temp.IsChecked), "d": self.cbo_t_d.SelectedItem or u'1/4"',
                     "s": max(0.05, self._num(self.txt_t_s.Text, 0.25))}
        st["roof_on"] = bool(self.chk_roof.IsChecked)
        roof = st.setdefault("roof", {})
        for combo, group in ((self.cbo_roof_inf, "inf"), (self.cbo_roof_sup, "sup")):
            mode = [k for k, n in ROOF_MODES if n == combo.SelectedItem]
            if mode:
                roof.setdefault(group, {})["mode"] = mode[0]
        roof.setdefault("inf", {})["d"] = a["inf"]["d"]
        roof.setdefault("sup", {})["d"] = a["sup"]["d"]
        types = st.setdefault("types", {})
        for group, combo_name, _ in TYPE_COMBOS:
            chosen = getattr(self, combo_name).SelectedItem
            if chosen and chosen != AUTO_TYPE:
                types[group] = chosen
            else:
                types.pop(group, None)
        self._fill_types()  # a diameter changed: its list (a type of another diameter dropped)
        self._show_kind(st["kind"])
        self.redraw()

    # -- drawing -------------------------------------------------------------------
    def redraw(self):
        if self.model is None:
            return
        try:
            st = self._settings()
            lib = rsl.brick_library(doc, st, self.bricks)
            self._plan, self._rib, self._warnings = self.model.plan(st, MM, self.splice, lib)
            self._roof_plan = None
            if self._roof_on():
                self._roof_plan = self._roof().plan(st, MM)
                if self._rib is not None:  # the vigueta bars cross the ridge: drawn from the roof
                    ax_ = self._rib["axis"]
                    self._plan = dict((k, v) for k, v in self._plan.items() if k not in ((sr.INF, ax_), (sr.SUP, ax_)))
            sets = sum(len(sr.bar_sets(v or [])) for v in self._plan.values())
            extra = u""
            if self._rib is not None:
                extra = u" Aligerado en {}: {} vigueta(s), {} ladrillo(s){}.".format(
                    self._rib["axis"].upper(), len(self._rib["viguetas"]), len(self._rib["bricks"]),
                    u"" if lib else u" (elige el tipo de ladrillo)")
            had = self.__dict__.get("_existing", {}).get(self.state.active, (0, 0))
            now = u"YA GENERADO: {} barra(s), {} ladrillo(s) - su configuraci\u00f3n guardada est\u00e1 cargada.  ".format(*had) \
                if (had[0] or had[1]) else u""
            self.txt_status.Text = now + u"{} apoyo(s) le\u00eddo(s); {} conjunto(s) de barras.{}{}".format(
                len(self.model.supports), sets, extra,
                (u"  Aviso: " + u"; ".join(self._warnings)) if self._warnings else u"")
        except Exception as e:
            self._plan, self._rib, self._warnings = {}, None, []
            self.txt_status.Text = u"No se pudo calcular el acero: {}".format(e)
        self._draw_plan()
        self._draw_cut(sr.X)
        self._draw_cut(sr.Y)

    def views_resized(self, sender, args):
        self._draw_plan()
        self._draw_cut(sr.X)
        self._draw_cut(sr.Y)

    def _grids(self):
        """[(name, (x, y), (x, y))] of the project's grid lines over the slab
        (local), cached per slab."""
        m = self.model
        cache = self.__dict__.setdefault("_grid_cache", {})
        key = id_of(m.element.Id)
        if key not in cache:
            x0, x1, y0, y1 = sr.extent(m.slab_tris)
            pad = 1.5
            out = []
            for g in DB.FilteredElementCollector(doc).OfClass(DB.Grid):
                c = g.Curve
                if not isinstance(c, DB.Line):
                    continue
                p0, p1 = m.f.local(c.GetEndPoint(0)), m.f.local(c.GetEndPoint(1))
                (ax, ay), (bx, by) = p0[:2], p1[:2]
                # clip the line to the slab's box (+ pad)
                pts = []
                dx, dy = bx - ax, by - ay
                for t in [0.0, 1.0] + [((v - ax) / dx) for v in (x0 - pad, x1 + pad) if abs(dx) > 1e-9] + \
                        [((v - ay) / dy) for v in (y0 - pad, y1 + pad) if abs(dy) > 1e-9]:
                    if 0.0 <= t <= 1.0:
                        x, y = ax + dx * t, ay + dy * t
                        if x0 - pad - 1e-6 <= x <= x1 + pad + 1e-6 and y0 - pad - 1e-6 <= y <= y1 + pad + 1e-6:
                            pts.append((t, x, y))
                if len(pts) >= 2:
                    pts.sort()
                    out.append((g.Name, pts[0][1:], pts[-1][1:]))
            cache[key] = out
        return cache[key]

    def _draw_plan(self):
        canvas = self.canvas_plan
        canvas.Children.Clear()
        m = self.model
        if m is None or canvas.ActualWidth < 10:
            return
        x0, x1, y0, y1 = sr.extent(m.slab_tris)
        own = (x0, x1, y0, y1)  # this slab's own extent (its direction arrow)
        try:  # a two-way roof: the other side too, the ridge between
            roof_view = self._roof_view()
        except Exception as e:
            roof_view = None
            self.txt_status.Text += u"  (No se pudo dibujar el otro lado del techo: {})".format(e)
        if roof_view:  # all the slabs of the run in the view
            ex0, ex1, ey0, ey1 = sr.extent([tri for sl in roof_view["slabs"] for tri in sl["tris"]])
            x0, x1, y0, y1 = min(x0, ex0), max(x1, ex1), min(y0, ey0), max(y1, ey1)
        fitted = rv.fit_frame(canvas.ActualWidth, canvas.ActualHeight, x0 - 1.4, y0 - 1.4, x1 + 1.4, y1 + 1.4)
        self._fitted[PLAN] = fitted
        frame = self.navs[PLAN].resolve(fitted)
        self._frames[PLAN] = frame
        ang = m.angle

        def T(x, y):  # the plan's frame (turned with the bricks) back to the slab's
            return m.from_frame(x, y)
        # the grids, behind
        gray = brush((150, 150, 160))
        for name, a, b in self._grids():
            rv._line(canvas, frame, a, b, gray, 1, dash=True)
            for q in (a, b):
                self._dot(canvas, frame, q[0], q[1], 0.0, brush((255, 255, 255)))
                rv._text(canvas, frame, q[0], q[1], name, brush=brush((60, 60, 80)), size=11, bold=True)
        for sl in (roof_view or {}).get("slabs", []):  # the other slabs, lighter: outline, supports, bricks
            for tri in sl["tris"]:
                rv._polygon(canvas, frame, tri, brush((232, 236, 241)))
            for tri, label in sl["supports"]:
                rv._polygon(canvas, frame, tri, brush((200, 203, 208) if label != u"COLUMNA" else (90, 90, 90)))
            for quad in sl["bricks"]:
                rv._polygon(canvas, frame, quad, brush(BRICK, 45), brush(BRICK, 120))
        for tri in m.slab_tris:
            rv._polygon(canvas, frame, tri, brush((240, 243, 246)))
        for s in m.supports:
            for tri in s["tris"]:
                rv._polygon(canvas, frame, tri, brush((200, 203, 208) if s["label"] != u"COLUMNA" else (90, 90, 90)))
        rib = getattr(self, "_rib", None)
        if rib is not None:
            fill, edge = brush(BRICK, 70), brush(BRICK, 160)
            for bk in rib["bricks"]:
                corners = [(bk["s0"], bk["t0"]), (bk["s1"], bk["t0"]), (bk["s1"], bk["t1"]), (bk["s0"], bk["t1"])]
                if rib["axis"] == sr.Y:
                    corners = [(t, s_) for s_, t in corners]
                rv._polygon(canvas, frame, [T(*q) for q in corners], fill, edge)
        for a, b, beam in (roof_view or {}).get("ridges", []):  # every roof's ridge: where its two waters meet
            rv._line(canvas, frame, a, b, brush((170, 40, 40)), 3, dash=not beam)
            rv._text(canvas, frame, (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0,
                     u"CUMBRERA" + (u" (viga)" if beam else u""), brush=brush((170, 40, 40)), size=11, bold=True)
        for (face, axis), lines in sorted(self._plan.items()):
            color = brush(COLORS[(face, axis)], 150 if face == sr.SUP else 110)
            for line in lines:
                p = line["pos"]
                for bar in line["bars"]:
                    a, b = ((bar["s0"], p), (bar["s1"], p)) if axis == sr.X else ((p, bar["s0"]), (p, bar["s1"]))
                    rv._line(canvas, frame, T(*a), T(*b), color, 1.4 if face == sr.SUP else 0.8,
                             dash=face == sr.INF and axis == sr.Y)
                    if bar.get("lap_at"):
                        l0, l1 = bar["lap_at"]
                        a, b = ((l0, p), (l1, p)) if axis == sr.X else ((p, l0), (p, l1))
                        rv._line(canvas, frame, T(*a), T(*b), brush((176, 74, 74), 160), 5)
        st = self._settings()
        fx0, fx1, fy0, fy1 = sr.extent(m.frame_slab())
        cuts = st.get("cuts") or {}
        purple = brush((127, 119, 221))
        for axis in (sr.X, sr.Y):
            c = cuts.get(axis)
            if c is None:
                continue
            a, b = ((fx0 - 0.4, c), (fx1 + 0.4, c)) if axis == sr.X else ((c, fy0 - 0.4), (c, fy1 + 0.4))
            a, b = T(*a), T(*b)
            rv._line(canvas, frame, a, b, purple, 2, dash=True)
            for q in (a, b):
                rv._text(canvas, frame, q[0], q[1], CUT_NAMES[axis].split(u"-")[0], brush=brush((83, 74, 183)), size=13, bold=True)
        if rib is not None:  # the viguetas' direction
            ox0, ox1, oy0, oy1 = own
            cx, cy = (ox0 + ox1) / 2.0, (oy0 + oy1) / 2.0
            ux, uy = T(1.0, 0.0) if rib["axis"] == sr.X else T(0.0, 1.0)
            L = 0.22 * min(ox1 - ox0, oy1 - oy0)
            a, b = (cx - ux * L, cy - uy * L), (cx + ux * L, cy + uy * L)
            dark = brush((200, 60, 20))
            rv._line(canvas, frame, a, b, dark, 4)
            for end, sgn in ((b, 1.0), (a, -1.0)):
                for side in (0.5, -0.5):
                    hx = end[0] - sgn * ux * 0.25 * L + side * (-uy) * 0.25 * L
                    hy = end[1] - sgn * uy * 0.25 * L + side * ux * 0.25 * L
                    rv._line(canvas, frame, end, (hx, hy), dark, 4)
            rv._text(canvas, frame, cx, cy + 0.15 * L, u"Viguetas  {:.1f}\u00b0".format(
                math.degrees(math.atan2(uy, ux)) % 180.0), brush=dark, size=12, bold=True)
        for sl in (roof_view or {}).get("slabs", []):  # each other slab's viguetas, as they'll be placed
            if not sl.get("dir"):
                continue
            px0, px1, py0, py1 = sr.extent(sl["tris"])
            cx, cy = (px0 + px1) / 2.0, (py0 + py1) / 2.0
            ux, uy = sl["dir"]
            n = math.hypot(ux, uy) or 1.0
            ux, uy = ux / n, uy / n
            L = 0.22 * min(px1 - px0, py1 - py0)
            a, b = (cx - ux * L, cy - uy * L), (cx + ux * L, cy + uy * L)
            dark = brush((200, 60, 20), 170)
            rv._line(canvas, frame, a, b, dark, 3)
            for end, sgn in ((b, 1.0), (a, -1.0)):
                for side in (0.5, -0.5):
                    hx = end[0] - sgn * ux * 0.25 * L + side * (-uy) * 0.25 * L
                    hy = end[1] - sgn * uy * 0.25 * L + side * ux * 0.25 * L
                    rv._line(canvas, frame, end, (hx, hy), dark, 3)
            rv._text(canvas, frame, cx, cy + 0.15 * L,
                     u"{}: {} lad.".format(sl["id"], sl["n_bricks"]) if sl["id"] in self.state.picked_ids
                     else u"{}: sin seleccionar".format(sl["id"]),
                     brush=dark, size=10, bold=True)
        rv._text(canvas, frame, x0 - 1.2, y1 + 1.2, u"X \u2192   Y \u2191", brush=brush((40, 40, 40)), size=10, anchor="left")

    def _draw_cut(self, axis):
        canvas = self.canvas_cut_x if axis == sr.X else self.canvas_cut_y
        canvas.Children.Clear()
        if axis == sr.X and getattr(self, "_roof_plan", None):
            self._draw_roof_cut(canvas)
            return
        m = self.model
        if m is None or canvas.ActualWidth < 10 or not self._plan:
            return
        st = self._settings()
        pos = (st.get("cuts") or {}).get(axis)
        if pos is None:
            return
        other = sr.Y if axis == sr.X else sr.X
        title = self.txt_cut_x if axis == sr.X else self.txt_cut_y
        title.Text = u"CORTE {}  (barras en {}, {} = {:.2f} m)".format(CUT_NAMES[axis], axis.upper(),
                                                                        u"y" if axis == sr.X else u"x", pos)
        chords = sr.line_intervals(m.frame_slab(), axis, pos)
        supports = sr.line_intervals(m.frame_supports(), axis, pos)
        if not chords:
            return
        h = m.thickness
        s_lo, s_hi = min(a for a, _ in chords), max(b for _, b in chords)
        # the slab as it is (2026-11-13, the user: the cuts didn't show its
        # slope): a sloped slab at its real heights, true scale; a level one
        # with its depth drawn k times (a thin slab over a long span)
        k = 1.0 if m.sloped else max(1.0, (s_hi - s_lo) / (h * 14.0))

        def Z(s, z):  # a height up from the slab's bottom there -> the drawing
            if not m.sloped:
                return z * k
            x, y = m.point_xy(axis, s, pos)
            return m.local_z(x, y, z)

        def along(a, b, z, n=24):  # the line at height z from a to b (on a slope: its profile)
            if not m.sloped:
                return [(a, Z(a, z)), (b, Z(b, z))]
            return [(a + (b - a) * i / float(n), Z(a + (b - a) * i / float(n), z)) for i in range(n + 1)]
        zs = [Z(s_, z_) for a, b in chords for s_ in (a, (a + b) / 2.0, b) for z_ in (0.0, h)]
        z_lo, z_hi = min(zs), max(zs)
        u = (s_hi - s_lo) / 40.0
        # the supports at the ends too (the bars get into them), up to 1 m past the slab
        v_lo = min([s_lo] + [max(a, s_lo - 1.0) for a, b in supports if b > s_lo - 1.0])
        v_hi = max([s_hi] + [min(b, s_hi + 1.0) for a, b in supports if a < s_hi + 1.0])
        fitted = rv.fit_frame(canvas.ActualWidth, canvas.ActualHeight, v_lo - 4.5 * u, z_lo - 12 * u,
                              v_hi + 7.0 * u, z_hi + 6 * u)  # room for the hooks' cotas at the ends
        self._fitted[axis] = fitted
        frame = self.navs[axis].resolve(fitted)
        self._frames[axis] = frame
        for a, b in supports:  # the beam / wall: from the slab's top down under it (the bars get into it)
            top_s, bot = along(a, b, h, 4), along(a, b, 0.0, 4)
            rv._polygon(canvas, frame, top_s + [(b, bot[-1][1] - 4.0 * u), (a, bot[0][1] - 4.0 * u)],
                        brush((215, 218, 223)), brush((150, 155, 165)))
        for a, b in chords:
            rv._polygon(canvas, frame, along(a, b, 0.0) + list(reversed(along(a, b, h))),
                        brush((238, 240, 243)), brush((60, 60, 60)))
        # the bricks cut (a ribbed slab): from the bottom up to 5 cm under the top
        rib = getattr(self, "_rib", None)
        if rib is not None:
            top = h - sr.ribbed(st)["top"]
            fill, edge = brush(BRICK, 90), brush(BRICK, 200)
            for bk in rib["bricks"]:
                if rib["axis"] == axis and bk["t0"] <= pos <= bk["t1"]:
                    a, b = bk["s0"], bk["s1"]
                elif rib["axis"] != axis and bk["s0"] <= pos <= bk["s1"]:
                    a, b = bk["t0"], bk["t1"]
                else:
                    continue
                rv._polygon(canvas, frame, along(a, b, 0.0, 4) + list(reversed(along(a, b, top, 4))), fill, edge)
        # the bars along the cut (the line nearest it), the others as dots
        cota = brush((150, 150, 30))
        for (face, ax), layer in sorted(self._plan.items()):
            if not layer:
                continue
            if ax == axis:
                color = brush(COLORS[(face, ax)])
                for line in sr.nearest_line(layer, pos):
                    for bar in line["bars"]:
                        if not any(min(bar["s1"], b) - max(bar["s0"], a) > 0.02 for a, b in chords):
                            continue  # another stretch of the slab (not in this cut)
                        pts = []
                        for (s0, z0), (s1, z1) in zip(bar["path"], bar["path"][1:]):
                            seg = along(s0, s1, z0, 12) if abs(z1 - z0) < 1e-9 else [(s0, Z(s0, z0)), (s1, Z(s1, z1))]
                            pts += seg if not pts else seg[1:]
                        for p, q in zip(pts, pts[1:]):
                            rv._line(canvas, frame, p, q, color, 2.5)
                        zb = self._bar_z(bar)
                        if bar.get("lap_at"):
                            l0, l1 = bar["lap_at"]
                            rv._polygon(canvas, frame, along(l0, l1, zb - 0.3 * u / k, 4)
                                        + list(reversed(along(l0, l1, zb + 0.3 * u / k, 4))), brush((176, 74, 74), 90))
                            rv._text(canvas, frame, (l0 + l1) / 2.0, Z((l0 + l1) / 2.0, zb) + (1.0 if face != sr.SUP else -1.0) * u,
                                     u"Emp. {:.2f}".format(l1 - l0), brush=brush((176, 74, 74)), size=9)
                        if face == sr.SUP and bar.get("support"):
                            self._bast_cotas(canvas, frame, line, bar, lambda s_: Z(s_, h) + 1.4 * u, u)
                        self._end_cotas(canvas, frame, line, bar, face, Z, h, u, cota)
            else:
                dots = brush(COLORS[(face, ax)])
                bar0 = [b_ for l_ in layer for b_ in l_["bars"]]
                if not bar0:
                    continue
                zz = self._bar_z(bar0[0])
                r = MM[bar0[0]["key"]] / 2000.0
                for p in sr.crossing(layer, pos):
                    self._dot(canvas, frame, p, Z(p, zz), r, dots)
        # clear spans under it
        y = z_lo - 5.5 * u
        for a, b in sr.clear_and_gaps(chords[0], supports)[0] if len(chords) == 1 else []:
            rv._line(canvas, frame, (a, y), (b, y), brush((42, 111, 214)), 1)
            rv._text(canvas, frame, (a + b) / 2.0, y - 0.9 * u, u"Ln {:.2f}".format(b - a), brush=brush((42, 111, 214)), size=9)
        for i, (text, key) in enumerate(self._legend(st)):
            rv._text(canvas, frame, s_lo + (i % 2) * 20 * u, z_lo - 7.8 * u - (i // 2) * 1.4 * u, text,
                     brush=brush(COLORS[key]), size=10, anchor="left")
        rv._text(canvas, frame, s_lo, z_lo - 7.8 * u - 3 * 1.4 * u,
                 u"Clic en una cota amarilla para editarla." + (u"  Alturas reales (losa inclinada)." if m.sloped else u""),
                 brush=brush((110, 110, 110)), size=9, anchor="left")

    def _end_cotas(self, canvas, frame, line, bar, face, Z, h, u, dim):
        """A bar's editable ends in the cut: how far it gets into the support
        past its face ("Entra") and its hook ("Gancho"), for all of its steel
        (sr.group_of: the inferior, the bastones, the temperature...)."""
        group = bar.get("group")
        if not group:
            return
        spans = line.get("spans") or []
        top = face == sr.SUP or face == u"temp"
        hooks = bar.get("hooks") or (False, False)
        path = bar["path"]
        for side in (0, 1):
            s_end = bar["s0"] if side == 0 else bar["s1"]
            if spans and not bar.get("support"):  # a bastón has its own length cotas
                face_s = spans[0][0] if side == 0 else spans[-1][1]
                inside = (face_s - s_end) if side == 0 else (s_end - face_s)
                if inside > 0.005:
                    # the top steel's over the slab (past the bastones' cotas), the bottom's under it
                    y = Z(s_end, h) + 2.9 * u if top else Z(s_end, 0.0) - 1.7 * u
                    rv._edit_text(canvas, frame, s_end - (0.0 if side == 0 else 2.6 * u), y,
                                  u"Entra {:.2f}".format(inside), u"end|{}|{}|{:.4f}".format(group, side, inside))
            if hooks[side]:
                p = path[0] if side == 0 else path[-1]
                q = path[1] if side == 0 else path[-2]
                leg = abs(p[1] - q[1])
                # outside the slab's end: the top steel's over it, the bottom's under it
                y = Z(s_end, h) + 0.9 * u if top else Z(s_end, 0.0) - 0.4 * u
                rv._edit_text(canvas, frame, s_end + (-3.6 * u if side == 0 else 0.4 * u), y,
                              u"Gancho {:.2f}".format(leg), u"leg|{}|{:.4f}".format(group, leg))

    def _legend(self, st):
        """[(text, color key)] of the steel shown."""
        rib = getattr(self, "_rib", None)
        if rib is not None:
            r = sr.ribbed(st)
            a = rib["axis"]
            other = sr.Y if a == sr.X else sr.X
            out = [(u"Vigueta inf.: 1\u00d8{} corrido".format(r["inf"]["d"]), (sr.INF, a)),
                   (u"Bastones: 1\u00d8{} (Ln/{:g} ext., Ln/{:g} int.)".format(
                       r["sup"]["d"], round(1 / r["sup"]["end_frac"], 2), round(1 / r["sup"]["frac"], 2)), (sr.SUP, a))]
            if r["temp"].get("on", True):
                out.append((u"Temperatura: \u00d8{}@{:g}".format(r["temp"]["d"], float(r["temp"]["s"])), (u"temp", other)))
            return out
        out = []
        for face, ax in sr.LAYERS:
            if not self._plan.get((face, ax)):
                continue
            cfg = st[face][ax]
            out.append((u"{} {}: \u00d8{}@{:g} ({:.2f} cm\u00b2/m)".format(
                u"Inf" if face == sr.INF else u"Sup", ax.upper(), cfg["d"], float(cfg["s"]),
                sr.steel_per_m(cfg["d"], float(cfg["s"]), MM)), (face, ax)))
        return out

    @staticmethod
    def _bar_z(bar):
        """The height of a bar's run (its longest flat stretch)."""
        best = None
        for (s0, z0), (s1, z1) in zip(bar["path"], bar["path"][1:]):
            if abs(z1 - z0) < 1e-6 and (best is None or abs(s1 - s0) > best[0]):
                best = (abs(s1 - s0), z0)
        return best[1] if best else bar["path"][0][1]

    def _draw_roof_cut(self, canvas):
        """The vigueta across the ridge, in its real profile: both slabs, the
        beams, the bars with their bends and every editable length."""
        plan = self._roof_plan
        if canvas.ActualWidth < 10 or not plan:
            return
        ts = sorted(plan)
        t = ts[len(ts) // 2]
        prof, bars = plan[t]
        self.txt_cut_x.Text = u"CORTE DE LA VIGUETA - techo a dos aguas (perfil real)"
        zs = [z for _, z in prof.top]
        fitted = rv.fit_frame(canvas.ActualWidth, canvas.ActualHeight, prof.s0 - 0.6, min(zs) - 0.9,
                              prof.s1 + 0.6, max(zs) + 0.8)
        self._fitted[sr.X] = fitted
        frame = self.navs[sr.X].resolve(fitted)
        self._frames[sr.X] = frame
        depth = max(prof.t[rr.A], prof.t[rr.B])
        bottom = rr.bar_path(prof, prof.s0, prof.s1, depth)
        band = list(prof.top) + list(reversed(bottom))
        rv._polygon(canvas, frame, band, brush((238, 240, 243)), brush((60, 60, 60)))
        for a, b in prof.supports:
            zt = prof.top_z((a + b) / 2.0)
            rv._rect(canvas, frame, a, zt - 0.45, b, zt, brush((200, 205, 214), 220), brush((120, 125, 140)))
        # the bricks of the row beside this vigueta, both waters, on the slope:
        # under the slab's top layer, down to its bottom
        try:
            view = self._roof_view()
        except Exception:
            view = None
        if view and view.get("roof_bricks"):
            top_layer = sr.ribbed(self._settings())["top"]
            # the row next to the cut vigueta on each water (their layouts may
            # be offset along the ridge)
            rows = {}
            for s0, s1, t0, t1 in view["roof_bricks"]:
                side = (s0 + s1) / 2.0 < 0.0
                rows.setdefault((side, round((t0 + t1) / 2.0, 2)), []).append((s0, s1))
            shown = []
            for side in (True, False):
                keys = [k for k in rows if k[0] == side]
                if keys:
                    shown += rows[min(keys, key=lambda k: abs(k[1] - t))]
            fill, edge = brush(BRICK, 110), brush(BRICK, 220)
            for s0, s1 in shown:
                th = prof.t[rr.A] if (s0 + s1) / 2.0 < 0.0 else prof.t[rr.B]
                quad = [(s0, prof.top_z(s0) - top_layer), (s1, prof.top_z(s1) - top_layer),
                        (s1, prof.top_z(s1) - th), (s0, prof.top_z(s0) - th)]
                rv._polygon(canvas, frame, quad, fill, edge)
        cols = {u"inf": brush(COLORS[(sr.INF, sr.X)]), u"sup": brush(COLORS[(sr.SUP, sr.X)])}
        for bar in bars:
            pts = bar["path"]
            for q0, q1 in zip(pts, pts[1:]):
                rv._line(canvas, frame, q0, q1, cols[bar["face"]], 2.5)
            # the bends over the ridge: clic = the mode
            for k in range(1, len(pts) - 1):
                a_, b_, c_ = pts[k - 1], pts[k], pts[k + 1]
                if abs(a_[0] - b_[0]) > 1e-6 and abs(c_[0] - b_[0]) > 1e-6:
                    self._roof_marker(canvas, frame, b_, u"roofmode|" + bar["face"])
        for bar in bars:
            for c in bar["cotas"]:
                s_mid = (c["s0"] + c["s1"]) / 2.0
                if c.get("hook"):
                    z = prof.top_z(s_mid) - depth - 0.25 if bar["face"] == u"inf" else prof.top_z(s_mid) + 0.18
                    label = u"Gancho {:.2f}".format(c["value"])
                else:
                    row = c.get("row", 0)
                    if bar["face"] == u"sup":
                        z = prof.top_z(s_mid) + 0.2 + 0.3 * row
                    else:
                        z = prof.top_z(s_mid) - depth - 0.22 - 0.3 * row
                    a_ = (c["s0"], prof.top_z(c["s0"]) + (z - prof.top_z(s_mid)))
                    b_ = (c["s1"], prof.top_z(c["s1"]) + (z - prof.top_z(s_mid)))
                    rv._line(canvas, frame, a_, b_, brush((150, 150, 30)), 1)
                    label = u"{:.2f}".format(c["value"])
                # the label at the cota's outer end: the two sides of the ridge apart
                x_lab = (min(c["s0"], c["s1"]) - 0.45) if c.get("side") == rr.A else (max(c["s0"], c["s1"]) + 0.05)
                rv._edit_text(canvas, frame, x_lab, z + 0.05, label, c["tag"])
        rv._text(canvas, frame, prof.s0, max(zs) + 0.6, u"Verde: inferior. Rojo: bastones. Medidas sobre la pendiente.",
                 brush=brush((90, 90, 90)), size=10, anchor="left")

    @staticmethod
    def _roof_marker(canvas, frame, p, tag):
        from System.Windows.Input import Cursors
        e = Ellipse()
        e.Width = e.Height = 14
        e.Fill = brush((255, 255, 255))
        e.Stroke = brush((240, 140, 20))
        e.StrokeThickness = 3
        e.Tag = tag
        e.Cursor = Cursors.Hand
        e.ToolTip = u"Clic: cómo pasa la cumbrera (doblez, continuo o anclado)"
        px, py = rv._px(frame, p[0], p[1])
        Canvas.SetLeft(e, px - 7)
        Canvas.SetTop(e, py - 7)
        canvas.Children.Add(e)

    def _bast_cotas(self, canvas, frame, line, bar, y_of, u):
        """A baston's dimensions, from the support faces out to its ends
        (y_of(s): the cota's height there - over a sloped slab, along it)."""
        gap = [g for g in line["gaps"] if sr.support_key(u"x" if bar["support"].startswith(u"x") else u"y", g) == bar["support"]]
        if not gap:
            return
        g0, g1 = gap[0]
        dim = brush((150, 150, 30))
        for side, lo, hi in ((0, bar["s0"], g0), (1, g1, bar["s1"])):
            if hi - lo < 0.05:
                continue
            rv._line(canvas, frame, (lo, y_of(lo)), (hi, y_of(hi)), dim, 1)
            for s in (lo, hi):
                rv._line(canvas, frame, (s, y_of(s) + 0.4 * u), (s, y_of(s) - 0.4 * u), dim, 1)
            mid = (lo + hi) / 2.0
            rv._edit_text(canvas, frame, mid - 1.2 * u, y_of(mid) + 0.7 * u, u"{:.2f}".format(hi - lo),
                          u"bast|{}|{}|{:.4f}|{:.4f}".format(bar["support"], side, g0 - bar["s0"], bar["s1"] - g1))

    @staticmethod
    def _dot(canvas, frame, x, y, radius_m, fill):
        r = max(2.5, radius_m * frame[0])
        e = Ellipse()
        e.Width = e.Height = 2 * r
        e.Fill = fill
        e.IsHitTestVisible = False
        px, py = rv._px(frame, x, y)
        Canvas.SetLeft(e, px - r)
        Canvas.SetTop(e, py - r)
        canvas.Children.Add(e)

    # -- mouse -----------------------------------------------------------------------
    def _plan_xy(self, args):
        scale, ox, oy = self._frames[PLAN]
        pt = args.GetPosition(self.canvas_plan)
        return (pt.X - ox) / scale, (oy - pt.Y) / scale, scale

    def plan_wheel(self, sender, args):
        fitted = self._fitted.get(PLAN)
        if fitted:
            self.navs[PLAN].wheel(fitted, args.GetPosition(self.canvas_plan), args.Delta)
            self._draw_plan()
        args.Handled = True

    def plan_down(self, sender, args):
        fitted = self._fitted.get(PLAN)
        if fitted is None:
            return
        if args.ChangedButton == MouseButton.Left and PLAN in self._frames and self.tool_dir.IsChecked:
            x, y, scale = self._plan_xy(args)
            edges = sr.outline_edges(self.model.slab_tris)
            for sp in self.model.supports:
                edges += sr.outline_edges(sp["tris"])
            hit = sr.nearest_edge_angle(edges, x, y)
            if hit and hit[0] * scale < 25:
                # the viguetas rest on what was clicked: perpendicular to it
                a = self._settings().setdefault("alig", {})
                if self.model.sloped:  # measured from its slope
                    a["rel"] = round((hit[1] + 90.0 - self.model.climb_angle()) % 180.0, 2)
                else:
                    a["angle"] = round((hit[1] + 90.0) % 180.0, 2)
                    a["dir"] = sr.X
                self.tool_dir.IsChecked = False
                self._fill_form()
                self.redraw()
            return
        if args.ChangedButton == MouseButton.Left and PLAN in self._frames:
            x, y, scale = self._plan_xy(args)
            x, y = self.model.into_frame(x, y)  # into the plan's frame
            cuts = self._settings().get("cuts") or {}
            best = None
            for axis, c in cuts.items():
                d = abs((y if axis == sr.X else x) - c) * scale
                if d < 8 and (best is None or d < best[0]):
                    best = (d, axis)
            if best:
                self._drag_cut = best[1]
                self.canvas_plan.CaptureMouse()
                return
        if args.ChangedButton in (MouseButton.Middle, MouseButton.Left):
            self.navs[PLAN].start_pan(fitted, args.GetPosition(self.canvas_plan))
            self.canvas_plan.CaptureMouse()

    def plan_move(self, sender, args):
        if self._drag_cut is not None:
            x, y, _ = self._plan_xy(args)
            x, y = self.model.into_frame(x, y)
            x0, x1, y0, y1 = sr.extent(self.model.frame_slab())
            v = (max(y0, min(y1, y)) if self._drag_cut == sr.X else max(x0, min(x1, x)))
            self._settings()["cuts"][self._drag_cut] = round(v, 3)
            self._draw_plan()
            return
        if self.navs[PLAN].pan(args.GetPosition(self.canvas_plan)):
            self._draw_plan()

    def plan_up(self, sender, args):
        if self._drag_cut is not None:
            axis = self._drag_cut
            self._drag_cut = None
            self.canvas_plan.ReleaseMouseCapture()
            self.navs[axis].reset()
            self._draw_cut(axis)
            return
        self.navs[PLAN].end_pan()
        self.canvas_plan.ReleaseMouseCapture()

    def turn90_click(self, sender, args):
        if self._settings() is None:
            return
        a = self._settings().setdefault("alig", {})
        if self.model.sloped:  # from its slope: down it <-> along the ridge
            a["rel"] = round((rsl.slope_turn(self._settings()) + 90.0) % 180.0, 2)
        else:
            current = a.get("angle")
            if current is None:
                current = sr.dominant_angle(self.model.slab_tris)
            a["angle"] = round((float(current) + 90.0) % 180.0, 2)
            a["dir"] = sr.X
        self._fill_form()
        self.redraw()

    def auto_dir_click(self, sender, args):
        if self._settings() is None:
            return
        a = self._settings().setdefault("alig", {})
        a["angle"] = None
        a["dir"] = None
        a["rel"] = None  # a sloped slab: down its slope
        self._fill_form()
        self.redraw()

    def plan_fit_click(self, sender, args):
        self.navs[PLAN].reset()
        self._draw_plan()

    def _cut_canvas(self, sender):
        return sender.Tag

    def cut_wheel(self, sender, args):
        axis = sender.Tag
        fitted = self._fitted.get(axis)
        if fitted:
            self.navs[axis].wheel(fitted, args.GetPosition(sender), args.Delta)
            self._draw_cut(axis)
        args.Handled = True

    def cut_down(self, sender, args):
        axis = sender.Tag
        fitted = self._fitted.get(axis)
        if fitted is None or args.ChangedButton != MouseButton.Middle:
            return
        self.navs[axis].start_pan(fitted, args.GetPosition(sender))
        sender.CaptureMouse()

    def cut_up(self, sender, args):
        self.navs[sender.Tag].end_pan()
        sender.ReleaseMouseCapture()

    def cut_move(self, sender, args):
        if self.navs[sender.Tag].pan(args.GetPosition(sender)):
            self._draw_cut(sender.Tag)

    def cut_fit_click(self, sender, args):
        self.navs[sender.Tag].reset()
        self._draw_cut(sender.Tag)

    def cut_left(self, sender, args):
        tag = getattr(args.OriginalSource, "Tag", None)
        if isinstance(tag, basestring) and tag.startswith(u"roofmode|"):
            group = tag.split(u"|")[1]
            choice = forms.SelectFromList.show([n for _, n in ROOF_MODES], button_name=u"Elegir", multiselect=False,
                                               title=u"{} en la cumbrera".format(u"Inferior" if group == u"inf" else u"Bastón de cumbrera"))
            if choice:
                self._settings().setdefault("roof", {}).setdefault(group, {})["mode"] = [k for k, n in ROOF_MODES if n == choice][0]
                self._fill_form()
                self.redraw()
            args.Handled = True
            return
        if isinstance(tag, basestring) and tag.startswith(u"roof|"):
            names = {u"dA": u"longitud de doblez dentro de la losa A", u"dB": u"longitud de doblez dentro de la losa B",
                     u"a": u"largo hacia la losa A (desde la cumbrera)", u"b": u"largo hacia la losa B (desde la cumbrera)",
                     u"A": u"bastón del alero A (desde la cara de la viga)", u"B": u"bastón del alero B (desde la cara de la viga)",
                     u"hA": u"gancho en la cumbrera (lado A)", u"hB": u"gancho en la cumbrera (lado B)"}
            field = tag.split(u"|")[2]
            value = forms.ask_for_string(default=u"", title=u"Acero Losa - techo",
                                         prompt=u"{} (m, sobre la pendiente; vacío = automático):".format(names.get(field, field)))
            if value is None:
                return
            rr.set_value(self._settings(), tag, max(0.0, self._num(value, 0.0)) if value.strip() else None)
            args.Handled = True
            self.redraw()
            return
        if isinstance(tag, basestring) and (tag.startswith(u"leg|") or tag.startswith(u"end|")):
            parts = tag.split(u"|")
            group = parts[1]
            st = self._settings()
            if parts[0] == u"leg":
                now = float(parts[2])
                value = forms.ask_for_string(
                    default=u"{:.2f}".format(now), title=u"Acero Losa",
                    prompt=u"Pata del gancho del acero {} (m; vale para todos sus ganchos; vacío: la general):".format(
                        GROUP_NAMES.get(group, group)))
                if value is None:
                    return
                legs = st.setdefault("legs", {})
                if value.strip():
                    legs[group] = round(max(0.0, self._num(value, now)), 3)
                else:
                    legs.pop(group, None)
            else:
                side, now = int(parts[2]), float(parts[3])
                value = forms.ask_for_string(
                    default=u"{:.2f}".format(now), title=u"Acero Losa",
                    prompt=u"Cuánto entra el acero {} en el apoyo {} desde su cara (m; nunca pasa el "
                           u"recubrimiento; vacío: hasta la cara opuesta menos el recubrimiento):".format(
                               GROUP_NAMES.get(group, group), u"inicial" if side == 0 else u"final"))
                if value is None:
                    return
                ends = st.setdefault("ends", {})
                pair = list(ends.get(group) or [None, None])
                pair[side] = round(max(0.0, self._num(value, now)), 3) if value.strip() else None
                if pair == [None, None]:
                    ends.pop(group, None)
                else:
                    ends[group] = pair
            args.Handled = True
            self.redraw()
            return
        if not (isinstance(tag, basestring) and tag.startswith(u"bast|")):
            return
        _, key, side, left, right = tag.split(u"|")
        side, left, right = int(side), float(left), float(right)
        value = forms.ask_for_string(default=u"{:.2f}".format(left if side == 0 else right), title=u"Acero Losa",
                                     prompt=u"Largo del bast\u00f3n (m) desde la cara del apoyo, {} (vale para todo ese "
                                            u"apoyo; vac\u00edo: el autom\u00e1tico):".format(
                                                u"izquierda" if side == 0 else u"derecha"))
        if value is None:
            return
        bast = self._settings().setdefault("bast", {})
        if not value.strip():
            bast.pop(key, None)
        else:
            v = max(0.0, self._num(value, left if side == 0 else right))
            pair = [left, right]
            pair[side] = v
            bast[key] = [round(pair[0], 3), round(pair[1], 3)]
        args.Handled = True
        self.redraw()

    def pick_click(self, sender, args):
        self.action = "pick"
        self.Close()

    def bricks_only_click(self, sender, args):
        if not self.state.picked_ids:
            forms.alert(u"Selecciona primero las losas.", title=u"Acero Losa")
            return
        alig = [i for i in self.state.picked_ids
                if settings_for(self.state, doc.GetElement(DB.ElementId(i)), self.bricks, 0.20).get("kind") == sr.ALIGERADA]
        if not alig:
            forms.alert(u"Los ladrillos de techo son para losas aligeradas (elige 'Aligerada' en Tipo de losa).",
                        title=u"Acero Losa")
            return
        self.action = "bricks"
        self.Close()

    def run_click(self, sender, args):
        if not self.state.picked_ids:
            forms.alert(u"Selecciona primero las losas.", title=u"Acero Losa")
            return
        self.action = "run"
        self.Close()


def pick(state):
    try:
        refs = revit.uidoc.Selection.PickObjects(ObjectType.Element, _FloorFilter(),
                                                 u"Selecciona las losas y pulsa Finalizar")
    except OperationCanceledException:
        return
    state.picked_ids = [id_of(r.ElementId) for r in refs]
    state.active = state.picked_ids[0] if state.picked_ids else None


def generate_all(state, models, splice):
    """Save the settings on each slab and (re)generate its bars."""
    bar_types = rc.BarTypes(doc)
    failed, count, warnings, bricks = [], 0, [], 0
    t = DB.Transaction(doc, "Acero losa")
    failures = rsl.DropFailing()  # a brick or bar Revit refuses goes alone, not everything
    opts = t.GetFailureHandlingOptions()
    opts.SetFailuresPreprocessor(failures)
    opts.SetForcedModalHandling(False)
    t.SetFailureHandlingOptions(opts)
    t.Start()
    try:
        rc.ensure_parameters(doc)
        fw_params.ensure_parameters(doc, "Acero", [(rsl.PARAM, True, [FLOORS_BIC], True)])
        # a roof's partner slab goes too, with the same steel
        ids = list(state.picked_ids)
        partners = getattr(state, "partners", {}) or {}
        for i in list(ids):
            st_i = state.settings.get(i) or {}
            j = partners.get(i)
            if j and st_i.get("kind") == sr.ALIGERADA and st_i.get("roof_on", True) and j not in ids:
                ids.append(j)
                if j in state.settings:  # set up in the window: kept (it turns as its partner, align_to_partner)
                    state.settings[j]["roof"] = st_i.get("roof") or {}
                    continue
                st_j = dict(st_i)
                st_j["cuts"] = {}
                st_j["alig"] = dict((k, v) for k, v in (st_i.get("alig") or {}).items()
                                    if k not in ("dir", "angle", "start"))  # its own slope, turned as the partner
                state.settings[j] = st_j
        roofs_done = set()
        bricks_done = {}  # id -> (model, rib): a partner's viguetas line up with them
        if state.active in ids:
            ids.remove(state.active)
            ids.insert(0, state.active)
        for element_id in ids:
            floor = doc.GetElement(DB.ElementId(element_id))
            settings = state.settings.get(element_id) or rsl.read_settings(floor)
            j = partners.get(element_id)
            roof_on = bool(j and settings.get("kind") == sr.ALIGERADA and settings.get("roof_on", True))
            if roof_on and j in state.settings:  # both keep the same roof steel
                state.settings[j]["roof"] = settings.get("roof") or {}
            try:
                model = models.get(element_id) or rsl.SlabModel(floor)
                lib = None
                if settings.get("kind") == sr.ALIGERADA:
                    # lined up with its partner first: its bars and bricks alike
                    lib = rsl.brick_library(doc, settings, rsl.brick_types(doc))
                    laid_out(element_id, model, settings, lib, bricks_done, splice)
                rsl.write_settings(floor, settings)
                rc.delete_generated(doc, floor)
                skip = None
                if roof_on:
                    ax_ = sr.X
                    skip = set([(sr.INF, ax_), (sr.SUP, ax_)])
                made, found = rsl.generate(model, settings, MM, type_picker(settings, bar_types), splice,
                                           tag=lambda r: rc._tag(r, floor), skip=skip)
                if roof_on and tuple(sorted((element_id, j))) not in roofs_done:
                    roofs_done.add(tuple(sorted((element_id, j))))
                    other = doc.GetElement(DB.ElementId(j))
                    rc.delete_generated(doc, other)
                    roof = rm.RoofModel(floor, other, {element_id: model, j: models.get(j) or rsl.SlabModel(other)})
                    roof_bars = roof.generate(settings, MM, type_picker(settings, bar_types),
                                              tag=lambda r, host: rc._tag(r, host))
                    count += sum(r.Quantity for r in roof_bars)
                count += sum(r.Quantity for r, _, _ in made)
                warnings += found
                # the bricks: their own button now, Ladrillo Losa (2026-11-26) - the
                # steel leaves them as they are
            except Exception as e:
                failed.append(u"Losa id {}: {}".format(element_id, e))
        t.Commit()
    except Exception:
        t.RollBack()
        raise
    if bricks:
        _refresh_view()
    return count, failed, warnings, bricks


def settings_for(state, floor, types, thickness):
    """The slab's settings: as edited in the window, else as saved on it,
    else its first ones (the kind from its type's name, the brick that fits)."""
    fid = id_of(floor.Id)
    if fid in state.settings:
        return state.settings[fid]
    st = rsl.read_settings(floor)
    p = floor.LookupParameter(rsl.PARAM)
    if not (p is not None and (p.AsString() or u"").strip()):
        name = doc.GetElement(floor.GetTypeId()).get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString().upper()
        st["kind"] = sr.ALIGERADA if u"ALIGERAD" in name else sr.MACIZA
        st["alig"] = {"brick": rsl.default_brick(types, thickness), "place": True}
    state.settings[fid] = st
    return st


def with_roof_partners(ids):
    """The picked slabs plus, for each sloped one, the slab across its ridge
    (roof_model.partner) not picked: a two-way roof gets both sides."""
    out = list(ids)
    for i in list(ids):
        other = partner_of(i)
        if other is not None and other not in out:
            out.append(other)
    return out


PARTNERS = {}  # floor id -> the floor id across its ridge (None: none), read once per run


def partner_of(element_id):
    if element_id not in PARTNERS:
        try:
            other = rm.partner(doc.GetElement(DB.ElementId(element_id)))
        except Exception:
            other = None
        PARTNERS[element_id] = id_of(other.Id) if other is not None else None
    return PARTNERS[element_id]


def align_to_partner(element_id, model, settings, done, lib):
    """A sloped slab whose partner across the ridge is already laid out
    (`done`: id -> (model, rib, settings)): it turns as the partner (the same
    turn from its own slope: both waters alike) and, running down the slope,
    its viguetas start where they line up with the partner's - one vigueta
    across the ridge (rsl.aligned_start)."""
    if not model.sloped:
        return
    other = partner_of(element_id)
    if other is None or other not in done:
        settings.setdefault("alig", {})["phase"] = None  # the reference: its own layout
        return
    pm, prib, pst = done[other]
    a = settings.setdefault("alig", {})
    a["rel"] = (pst.get("alig") or {}).get("rel")
    turn = rsl.slope_turn(settings)
    mirror = None
    if abs(turn - 90.0) < 1e-6:
        # along the ridge: the two waters symmetric about it (a vigueta's
        # mirror across the ridge is the other water's vigueta)
        roof = rm.RoofModel(pm.element, model.element, {other: pm, element_id: model})

        def mirror(w):
            s, t = roof.to_frame(w.X * FT, w.Y * FT)
            x, y = roof.to_world(-s, t)
            return DB.XYZ(x / FT, y / FT, w.Z)
    elif turn != 0.0:
        a["start"], a["phase"] = 0.0, None  # any other turn: no partner to line up with
        return
    # on the partner's grid: the first vigueta where it falls, a cut brick by the face
    a["phase"] = rsl.aligned_phase(pm, prib, model, settings, mirror)
    a["start"] = 0.0


def laid_out(element_id, model, settings, lib, done, splice=None):
    """The slab's ribbed layout (its rib) lined up in its roof: a partner
    already done -> on its grid (align_to_partner); the first slab of a
    two-way roof -> on its own grid run to both faces (a cut brick by each,
    a vigueta wherever the grid falls), so the other water mirrors it the
    same whichever slab comes first."""
    align_to_partner(element_id, model, settings, done, lib)
    rib = model.plan(settings, MM, splice, lib)[1]
    a = settings.setdefault("alig", {})
    if (model.sloped and a.get("phase") is None and partner_of(element_id) is not None
            and rib and rib.get("viguetas")):
        a["phase"] = round(rib["viguetas"][0], 4)  # its own grid, from both faces
        rib = model.plan(settings, MM, splice, lib)[1]
    done[element_id] = (model, rib, settings)
    return rib


def brick_layouts(state, models, types):
    """What 'solo ladrillos' places and the plan shows - one logic for both:
    the picked slabs and the slab across each ridge (both waters of every
    roof), the active one first. A slab with no setup of its own takes the
    active's (its brick, layout and turn), each slab down its own slope; a
    partner turns as its first slab and lines its viguetas up with it.
    Returns ([(id, model, settings, lib, rib)], failed)."""
    ref = state.settings.get(state.active) if state.active else None
    if not (ref and ref.get("kind") == sr.ALIGERADA):
        ref = next((s for s in state.settings.values() if s.get("kind") == sr.ALIGERADA), None)
    ids = with_roof_partners(state.picked_ids)
    if state.active in ids:
        ids.remove(state.active)
        ids.insert(0, state.active)
    out, failed, done = [], [], {}
    for element_id in ids:
        floor = doc.GetElement(DB.ElementId(element_id))
        if element_id not in models:
            models[element_id] = rsl.SlabModel(floor)
        model = models[element_id]
        p = floor.LookupParameter(rsl.PARAM)
        own = element_id in state.settings or (p is not None and (p.AsString() or u"").strip())
        settings = settings_for(state, floor, types, model.thickness)
        if ref is not None and settings is not ref and (not own or settings.get("kind") != sr.ALIGERADA):
            settings["kind"] = sr.ALIGERADA
            settings["alig"] = dict((k, v) for k, v in (ref.get("alig") or {}).items()
                                    if k not in ("dir", "angle", "start"))
        if settings.get("kind") != sr.ALIGERADA:
            failed.append(u"Losa id {}: no es aligerada (elige 'Aligerada' en su configuración)".format(element_id))
            continue
        if ref is not None and settings is not ref and model.sloped:
            # the turn chosen in the window (from the slope) goes to every sloped slab of the run
            settings.setdefault("alig", {})["rel"] = (ref.get("alig") or {}).get("rel")
        lib = rsl.brick_library(doc, settings, types)
        if not lib:
            failed.append(u"Losa id {}: no hay tipo de ladrillo elegido".format(element_id))
            continue
        try:
            rib = laid_out(element_id, model, settings, lib, done)
        except Exception as e:
            failed.append(u"Losa id {}: {}".format(element_id, e))
            continue
        out.append((element_id, model, settings, lib, rib))
    return out, failed


def place_bricks_only(state, models):
    """Only the roof bricks of the picked ribbed slabs (their steel left as
    it is): the old bricks of each replaced, laid out as the plan shows them
    (brick_layouts). Returns (placed, failed)."""
    placed = 0
    t = DB.Transaction(doc, "Ladrillos de techo")
    failures = rsl.DropFailing()
    opts = t.GetFailureHandlingOptions()
    opts.SetFailuresPreprocessor(failures)
    opts.SetForcedModalHandling(False)
    t.SetFailureHandlingOptions(opts)
    t.Start()
    try:
        fw_params.ensure_parameters(doc, "Acero", [(rsl.PARAM, True, [FLOORS_BIC], True)])
        types = rsl.brick_types(doc)
        layouts, failed = brick_layouts(state, models, types)
        picked = set(state.picked_ids)
        for element_id, model, settings, lib, rib in layouts:
            if element_id not in picked:
                continue  # the slab across the ridge: only to line the viguetas up, no bricks of its own
            floor = model.element
            try:
                rsl.write_settings(floor, settings)
                rsl.delete_bricks(doc, floor)
                model.plan(settings, MM, None, lib)  # its frame (angle) as laid out
                placed += rsl.place_bricks(model, rib, types)
            except Exception as e:
                failed.append(u"Losa id {}: {}".format(element_id, e))
        t.Commit()
    except Exception:
        t.RollBack()
        raise
    if placed:
        _refresh_view()
    return placed, failed


def _refresh_view():
    """The view redrawn after many bricks cut their slabs: else it may keep
    showing the slabs open over the bricks (holes, loose strips)."""
    try:  # the transaction committed has regenerated the model: only the view
        revit.uidoc.RefreshActiveView()
    except Exception:
        pass


# --- main -------------------------------------------------------------------
if __name__ == "__main__":
    state = State()
    pre = selection_hosts.expand(doc, revit.uidoc.Selection.GetElementIds())  # a bar / brick: its element
    state.picked_ids = [id_of(e.Id) for e in pre if e is not None and isinstance(e, DB.Floor)]
    xaml = os.path.join(SCRIPT_DIR, "AceroForm.xaml")
    models = {}
    while True:
        window = LosaWindow(xaml, state, models)
        window.ShowDialog()
        if window.action == "pick":
            pick(state)
            continue
        break
    if window.action == "bricks":
        placed, failed = place_bricks_only(state, models)
        msg = u"Ladrillos de techo colocados: {} (el acero no se modific\u00f3).".format(placed)
        if failed:
            msg += u"\n\nNo se pudo:\n- " + u"\n- ".join(failed)
        forms.alert(msg, title=u"Acero Losa")
    if window.action == "run":
        state.partners = dict(getattr(window, "_partners", {}))
        count, failed, warnings, bricks = generate_all(state, models, window.splice)
        msg = u"Acero de losa: {} barra(s) creada(s).".format(count)
        if bricks:
            msg += u"\nLadrillos de techo colocados: {}.".format(bricks)
        if warnings:
            msg += u"\n\nAvisos:\n- " + u"\n- ".join(sorted(set(warnings)))
        if failed:
            msg += u"\n\nNo se pudo generar:\n- " + u"\n- ".join(failed)
        forms.alert(msg, title=u"Acero Losa")
