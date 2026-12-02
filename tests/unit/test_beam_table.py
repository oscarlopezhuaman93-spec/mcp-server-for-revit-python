# -*- coding: utf-8 -*-
"""Cuadro Vigas: its bars inside the stirrup and its labels (2026-12-02)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "revit_mcp"))
import beam_table as bt  # noqa: E402

MM = {'3/8"': 9.5, '1/2"': 12.7, '5/8"': 15.9}


class Item(object):
    mark = "VC"
    polygon = [(-0.125, -0.25), (0.125, -0.25), (0.125, 0.25), (-0.125, 0.25)]
    cfg = {"EA_Estribo_Borde_Diametro": '3/8"', "EA_Estribo_Borde_Distribucion": "1@0.05, rto@0.20"}

    def __init__(self, middle='5/8"'):
        loop = [(-0.08, -0.205), (0.08, -0.205), (0.08, 0.205), (-0.08, 0.205)]
        self.design = {"stirrups": [("borde", loop, 0.0, False)], "ties": [],
                       "bars": [(x, y, middle if x == 0 else '5/8"')
                                for y in (0.197, -0.197) for x in (-0.072, 0.0, 0.072)]}


def P(p):
    return (p[0] * 40.0, -p[1] * 40.0)


def test_bars_inside_the_stirrup():
    touch = (9.5 + 15.9) / 2000.0
    for x, y, key in bt.bars_of(Item(), MM):
        assert 0.08 - abs(x) >= touch - 1e-6 and 0.205 - abs(y) >= touch - 1e-6


def test_one_label_a_leader_per_row():
    n = bt.notes(Item(), P, MM)
    assert [q["text"] for q in n["labels"]] == [u'6Ø5/8"']
    label = n["labels"][0]
    assert label["at"] == pytest.approx([5.0 + bt.LABEL_AT, 0.0], abs=1e-6)
    assert len(label["leaders"]) == 2
    for elbow, end in label["leaders"]:  # along the row, to its left bar
        assert elbow[1] == end[1] and elbow[0] == pytest.approx(5.0 + bt.ELBOW) and end[0] < 0


def test_two_diameters_apart():
    labels = bt.notes(Item('1/2"'), P, MM)["labels"]
    assert [q["text"] for q in labels] == [u'4Ø5/8"', u'2Ø1/2"']
    assert labels[1]["at"][1] - labels[0]["at"][1] >= bt.LABEL_STEP - 1e-6
    assert all(elbow is None for elbow, _ in labels[1]["leaders"])  # the middle bars: straight to them
