import pytest

from haadic.core.techno import get_file, is_installed
from haadic.io.readers.magic_tech import MagicTech

pytestmark = pytest.mark.skipif(not is_installed("sky130"), reason="PDK not installed.")


def test_magic_tech():
    mt = MagicTech(get_file("sky130", "magic_tech"))
    assert len(mt.gdsii) == 71
    assert mt.gdsii[0].name == "NWELL"
    assert mt.gdsii[0].alias == ["NWELL", "NWELLT", "NWELLP"]
    assert mt.gdsii[0].gdsii_layer == (64, 20)
    assert not mt.gdsii[0].is_port


def test_magic_tech_find_layer():
    mt = MagicTech(get_file("mock", "magic_tech"))
    poly = mt.find_layer("poly")
    nsdm = mt.find_layer("nsdm")
    assert poly is not None and poly.gdsii_layer == (66, 20)
    assert nsdm is not None and nsdm.gdsii_layer == (93, 44)
