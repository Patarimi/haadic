from pathlib import Path

import pytest
from pydantic import ValidationError

from haadic.core import techno
from haadic.core.techno import MagicLayerConfig, PDKConfig

pdk_exp = {"sky130", "asap7", "gf180mcu"}


@pytest.mark.parametrize("pdk", pdk_exp)
def test_install_pdk(pdk):
    techno.install(pdk)


@pytest.mark.parametrize("pdk_name", pdk_exp)
def test_is_installed(pdk_name):
    assert techno.is_installed(pdk_name) is True


def test_list_pdk():
    pdk_act = techno.available_pdk()
    assert isinstance(pdk_act, set)
    assert pdk_act == pdk_exp | {"mock"}


loading_exp = [["sky130", "sky130A"], ["asap7", "asap7"], ["gf180mcu", "gf180mcuD"]]


@pytest.mark.parametrize("pdk, base_dir", loading_exp)
def test_load_pdk(pdk, base_dir):
    tech = techno.load_pdk(pdk)
    assert isinstance(tech, techno.PDKConfig)
    assert tech.base_dir == base_dir
    path = techno.get_file(pdk, "layermap")
    assert Path(path).is_file()


def test_read_tech_validates_pdk_schema(tmp_path):
    config_file = tmp_path / "techno.json"
    config_file.write_text(
        """{
  "custom": {
    "base_dir": "pdk",
    "magic_layers": {
      "gate": {
        "layer": "POLY",
        "pin": "POLY_PIN"
      }
    }
  }
}"""
    )

    config = techno._read_tech(config_file)

    assert config["custom"]["magic_layers"] == {
        "gate": MagicLayerConfig(layer="POLY", pin="POLY_PIN")
    }


def test_read_tech_rejects_unknown_pdk_fields(tmp_path):
    config_file = tmp_path / "techno.json"
    config_file.write_text('{"custom": {"base_dir": "pdk", "unknown": "value"}}')

    with pytest.raises(ValidationError):
        techno._read_tech(config_file)


def test_read_tech_rejects_unknown_magic_layer_roles(tmp_path):
    config_file = tmp_path / "techno.json"
    config_file.write_text(
        """{
  "custom": {
    "base_dir": "pdk",
    "magic_layers": {
      "gate_layer": "POLY"
    }
  }
}"""
    )

    with pytest.raises(ValidationError):
        techno._read_tech(config_file)


def test_print_pdk(capsys):
    techno.print_pdk()
    captured = capsys.readouterr()
    for pdk in pdk_exp:
        assert pdk in captured.out


def test_add_reference(tmp_path):
    pdk_name = "sky130"
    ref_name = "techlef"
    path_file = "test_file.lef"
    path_tech = tmp_path / "techno.json"
    (tmp_path / path_file).touch()
    path_tech.write_text(
        f"""{{
    "sky130": {{
        "base_dir": "{tmp_path.as_posix()}"
    }}
}}"""
    )
    techno.add_reference(pdk_name, ref_name, Path(path_file), path_tech)
    pdk = techno.load_pdk(pdk_name, str(path_tech))
    assert ref_name in pdk.root
    assert pdk[ref_name] == str(path_file)


def test_read_tech_validates_json(tmp_path):
    path_wrong_tech = tmp_path / "techno.json"
    path_wrong_tech.write_text('{"sky130": {"base_dir": 130}}')

    with pytest.raises(ValidationError):
        techno._read_tech(path_wrong_tech)

    path_good_tech = tmp_path / "techno_g.json"
    path_good_tech.write_text('{"sky130": {"base_dir": "130"}}')
    assert list(techno._read_tech(path_good_tech).keys()) == ["sky130"]
    assert dict(techno._read_tech(path_good_tech)["sky130"]) == {"base_dir": "130"}
