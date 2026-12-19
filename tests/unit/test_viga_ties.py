"""Acero Viga: a beam whose only transverse steel is a crosstie."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "revit_mcp"))

import viga_spec as rs  # noqa: E402

A, B = (0.0, 0.06), (0.0, -0.06)


def _design(ties, stirrups=()):
    design = rs.empty_design()
    design["ties"] = list(ties)
    design["stirrups"] = list(stirrups)
    return design


def test_ties_alone_take_the_edge_settings():
    design = _design([(rs.KIND_CONFINEMENT, A, B)])
    assert rs.ties_as_edge(design, False)["ties"] == [(rs.KIND_EDGE, A, B)]
    assert design["ties"][0][0] == rs.KIND_CONFINEMENT  # the drawing given is not touched


def test_ties_stay_confinement_with_a_distribution_or_a_stirrup():
    tie = (rs.KIND_CONFINEMENT, A, B)
    assert rs.ties_as_edge(_design([tie]), True)["ties"] == [tie]
    stirrup = (rs.KIND_EDGE, [A, B, (0.05, 0.0)], 0.005, False)
    assert rs.ties_as_edge(_design([tie], [stirrup]), False)["ties"] == [tie]
