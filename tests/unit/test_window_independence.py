"""Each window keeps its own behavior: a shared module's defaults are the
original window's, a new window opts in with its own parameters
(docs/INDEPENDENCIA_DE_VENTANAS.md). These read the sources, so they run
without Revit."""
import io
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
PANEL = os.path.join(ROOT, "BOKI Estructura.tab", "Acero.panel")


def read(*parts):
    return io.open(os.path.join(ROOT, *parts), encoding="utf-8").read()


def test_acero_columna_neighbors_stay_beams_slabs_footings():
    src = read("revit_mcp", "rebar_columns.py")
    block = re.search(r"^NEIGHBOR_CATEGORIES = \((.*?)^\)", src, re.S | re.M).group(1)
    labels = re.findall(r'u"([A-Z]+)"', block)
    assert labels == ["VIGA", "LOSA", "ZAPATA"]


def test_only_acero_muro_asks_for_the_wider_neighbors():
    columna = read("BOKI Estructura.tab", "Acero.panel", "Acero.pushbutton", "script.py")
    muro = read("BOKI Estructura.tab", "Acero.panel", "Acero Muro.pushbutton", "script.py")
    assert "WALL_NEIGHBOR_CATEGORIES" not in columna
    assert "categories=rc.WALL_NEIGHBOR_CATEGORIES" in muro


def test_every_steel_window_has_its_own_folder_and_form():
    for button in ("Acero", "Acero Viga", "Acero Muro", "Acero Cimentacion", "Acero Escalera"):
        folder = os.path.join(PANEL, button + ".pushbutton")
        assert os.path.isfile(os.path.join(folder, "script.py")), button
        assert os.path.isfile(os.path.join(folder, "AceroForm.xaml")), button


def test_each_button_has_its_own_settings_section():
    """(2026-12-16) No two buttons share a pyRevit settings section: a
    switch turned off in one window (continuous bars) turned it off in the
    others."""
    import glob
    import io
    import os
    import re
    root = os.path.join(os.path.dirname(__file__), "..", "..", "BOKI Estructura.tab")
    seen = {}
    for path in glob.glob(os.path.join(root, "*", "*.pushbutton", "script.py")) + \
            glob.glob(os.path.join(root, "*", "*", "*.pushbutton", "script.py")):
        text = io.open(path, encoding="utf-8").read()
        for section in re.findall(r'^CONFIG_SECTION = "([^"]+)"', text, re.M):
            assert section not in seen, "{} y {} comparten {}".format(seen.get(section), path, section)
            seen[section] = path
    assert "OLSTR_Acero" not in seen


def test_inner_top_leg_bends_into_the_column():
    """(2026-12-16) two bars on one line, both bending into the beam: the
    inner one bends into the column, the outer keeps its way."""
    import columna_spec as cs
    k = u'5/8"'
    items = [(-0.089, -0.189, k, {"dir_top": (0.0, -1.0), "leg_top": 0.25}),
             (-0.089, -0.089, k, {"dir_top": (0.0, -1.0), "leg_top": 0.25}),
             (-0.089, 0.189, k, {"dir_top": (-1.0, 0.0), "leg_top": 0.25})]
    assert cs.inner_top_legs_inward(items, 0.15, 0.25, 0.04) == [1]
    assert items[0][3]["dir_top"] == (0.0, -1.0)
    assert items[1][3]["dir_top"] == (0.0, 1.0)
    assert abs(items[1][3]["leg_top"] - 0.25) < 1e-9 or items[1][3]["leg_top"] <= 0.25 - 0.0
    assert items[2][3]["dir_top"] == (-1.0, 0.0)


def test_face_middle_bar_bends_toward_the_middle():
    import columna_spec as cs
    k = u'5/8"'
    items = [(0.0, 0.194, k, {"dir_top": (1.0, 0.0), "leg_top": 0.21, "dir_bottom": (1.0, 0.0)}),
             (0.089, 0.189, k, {"dir_top": (1.0, 0.0), "leg_top": 0.25})]
    assert cs.inner_top_legs_inward(items, 0.15, 0.25, 0.04) == [0]
    assert items[0][3]["dir_top"] == (0.0, -1.0) and abs(items[0][3]["leg_top"] - 0.21) < 1e-9
    assert items[0][3]["dir_bottom"] == (-0.0, 1.0)
