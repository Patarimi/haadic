"""Module for managing technology files and PDK installations in the haadic design flow."""

import functools
import logging
import os
import tarfile
import urllib.request
import zipfile
from dataclasses import field
from os.path import isdir
from pathlib import Path
from subprocess import run
from typing import Literal, Self, get_args

from cyclopts import App
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, RootModel, model_validator
from rich import print
from rich.console import Console
from rich.table import Table

from haadic._config import DATA_DIR

logger = logging.getLogger(__name__)
console = Console(stderr=True)
pkd_app = App("pdk", help="Manage the PDKs")

"""PATHS: define search paths for techno.json and design.json"""
PATHS = [DATA_DIR / "techno.json", Path(os.getcwd()) / "design.json"]
PDK_INSTALL_DIR = Path(
    os.getenv("PDK_ROOT") or os.path.join(os.path.expanduser("~"), ".ciel")
)

MagicLayerRole = Literal["gate", "active", "nwell", "pwell", "nplus", "pplus"]


class MagicLayerConfig(BaseModel):
    """Represents a Magic layer in the PDK configuration."""

    layer: str
    pin: str | None = None

    def post_init(self) -> None:
        """Ensure that pin is set to layer if not provided."""
        if self.pin is None:
            self.pin = f"{self.layer}T"


class PDKConfig(BaseModel):
    """
    Validated configuration for one PDK in techno.json.

    :param base_dir: base directory of the PDK installation.
    :param source_url: URL to download the PDK from or `ciel` for CIEL-managed PDKs.
    :param version: version of the PDK (for CIEL-managed PDKs).
    :param techlef: path to the LEF file for the PDK.
    :param haadic: path to the HAADIC JSON file for the PDK.
    :param lib_spice: path to the SPICE model library for the PDK.
    :param section: section of the PDK to use (for models with multiple sections).
    :param layermap: path to the layer map file for the PDK.
    :param magic_rc: path to the Magic RC file for the PDK.
    :param magic_tech: path to the Magic technology file for the PDK.
    :param magic_layers: mapping of frontend layer (gate, active, etc.) to Magic layer names.
    :param ekv_model: path to the EKV model file for the PDK.
    :param process: path to the process file for the PDK.
    """

    model_config = ConfigDict(extra="forbid")

    base_dir: Path
    source_url: AnyHttpUrl | Literal["ciel"] | None = None
    techlef: Path | None = None
    haadic: Path | None = None
    lib_spice: Path | None = None
    layermap: Path | None = None
    magic_rc: Path | None = None
    magic_tech: Path | None = None
    ekv_model: Path | None = None
    version: str | None = None
    process: Path | None = None
    section: str | None = None
    magic_layers: dict[MagicLayerRole, str | MagicLayerConfig] = field(
        default_factory=dict
    )

    @model_validator(mode="after")
    def post_init(self) -> Self:
        """Ensure that magic_layers is always a dictionary, even if not provided."""
        for role, layer in self.magic_layers.items():
            if isinstance(layer, str):
                self.magic_layers[role] = MagicLayerConfig(layer=layer)
            elif isinstance(layer, dict):
                self.magic_layers[role] = MagicLayerConfig(**layer)
        return self

    def __setitem__(self, item: str, value: str | None) -> None:
        """Set a configuration value by key."""
        setattr(self, item, value)

    def __getitem__(self, item: str) -> str | None:
        """Get a configuration value by key."""
        return getattr(self, item)


"""Handled_key: Define the keys that are handled in the PDK configuration."""
Handled_key = Literal.__getitem__(tuple(PDKConfig.model_fields))


class TechnoFile(RootModel[dict[str, PDKConfig]]):
    """Validated top-level PDK mapping in techno.json."""

    def __getitem__(self, item: str) -> PDKConfig:
        """Get a PDK configuration by name."""
        return self.root[item]

    def available_pdk(self) -> set[str]:
        """Return a set of available PDK names."""
        return set(self.root.keys())


class PDKConfig(RootModel[dict[Handled_key, str]]):
    """A PDK configuration."""

    def __getitem__(self, key: str):
        """Return the configuration of the current PDK."""
        return self.root[key]

    def __setitem__(self, key: str, value: str):
        """Edit the value of the configuration."""
        if key not in get_args(Handled_key):
            raise KeyError(f"Unknown key {key}. Valid keys are : {Handled_key}.")
        self.root[key] = value

    def keys(self):
        """Return the list of all defined configurations."""
        return self.root.keys()

    def items(self):
        """Return the list of all configurations and their associated value."""
        return self.root.items()

    def get(self, key: str, default: str = "") -> str:
        """Return the configuration of the current PDK."""
        return self.root.get(key, default)


class TechnoFile(RootModel[dict[str, PDKConfig]]):
    """Validated technology configuration loaded from JSON."""

    def __getitem__(self, key: str):
        """Return the selected PDK."""
        return self.root[key]

    def keys(self):
        """Return the list of all defined configurations."""
        return self.root.keys()


@pkd_app.command(name="install")
def install(pdk_name: str) -> None:
    """
    Install the _pdk_name_ technology in its default location.

    :param str pdk_name: name of the PDK to be installed.
    """
    base_install = Path(PDK_INSTALL_DIR)
    tech = load_pdk(pdk_name)
    base_url = tech.source_url
    if not base_url:
        raise ValueError(f"PDK {pdk_name} has no source_url defined in techno.json")
    cmd = []
    if os.name == "nt":
        proc = run(
            "powershell [Security.Principal.WindowsIdentity]::GetCurrent().Groups -contains 'S-1-5-32-544'",
            capture_output=True,
            shell=True,
            text=True,
            check=False,
        )
        if "True" not in proc.stdout:
            cmd += ["sudo"]

    if base_url == "ciel":
        cmd += [
            "ciel",
            "enable",
            "--pdk",
            pdk_name,
            "--pdk-root",
            str(base_install),
            tech.version,
        ]
        run(cmd, capture_output=False, text=True, check=False)
        return
    if not (isdir(base_install / pdk_name)):
        os.makedirs(base_install / pdk_name)
    opener = urllib.request.build_opener()
    opener.addheaders = [
        (
            "User-Agent",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)",
        )
    ]
    urllib.request.install_opener(opener)
    logger.info("downloading files, might take some times...")
    ext = ".zip" if ".zip" in str(base_url) else ".tar.bz2"
    file_name = (base_install / pdk_name).with_suffix(ext)
    logger.info(f"download complete, file available at {file_name}")
    urllib.request.urlretrieve(str(base_url), file_name)
    logger.info("extracting, please wait...")
    if ext == ".tar.bz2":
        with tarfile.open(file_name, mode="r") as bz:
            bz.extractall(base_install / pdk_name)
    else:
        with zipfile.ZipFile(file_name, mode="r") as zp:
            zp.extractall(base_install / pdk_name)
    os.remove(file_name)


@pkd_app.command(name="list")
def print_pdk() -> None:
    """Display the list of available PDK."""
    process_d = available_pdk()
    table = Table(
        "Name",
        "Status",
        "Installation Folder",
        show_header=True,
        box=None,
        title="Available PDK",
    )
    for k in process_d:
        table.add_row(
            k,
            "[green]installed[/green]" if is_installed(k) else "not installed",
            str(get_file(k, "base_dir")) if is_installed(k) else "-",
        )
    print(table)


def available_pdk() -> set[str]:
    """
    Return a set of PDK names discovered in configured PATHS.

    Scans `PATHS` for JSON entries and aggregates available PDK keys.
    """
    process_l = set()
    for path in PATHS:
        if os.path.isfile(path):
            process_d = _read_tech(path)
            process_l |= process_d.available_pdk()
    return process_l


def is_installed(pdk_name: str) -> bool:
    """Check if a PDK is installed."""
    return isdir(get_file(pdk_name, "base_dir"))


@functools.cache
def load_pdk(pdk_name: str, path: str | None = None) -> PDKConfig:
    """
    Load the PDKConfig for a PDK by name.

    Args:
        pdk_name: the PDK name to load (one of `Available_PDK`).
        path: optional path to a JSON file or directory to prioritize when searching.

    Returns:
        A dict containing the PDK metadata as parsed from techno.json / design.json.

    Raises:
        KeyError: if the PDK name cannot be found.

    """
    if path is not None:
        PATHS.insert(0, Path(path))
        logger.info(f"Paths list updated: {PATHS}")
    for file in PATHS:
        if not os.path.isfile(file):
            continue
        tech = _read_tech(file)
        if pdk_name in tech.available_pdk():
            return tech[pdk_name]
    raise KeyError(f"{pdk_name} not found in {path} or local design.json")


def add_reference(
    pdk_name: str,
    ref_name: str,
    path_file: Path,
    path_tech: Path | None = None,
) -> None:
    """
    Add a reference file to the techno.json file.

    The reference file can be a LEF, a SPICE model or a HAADIC json file.


    :param pdk_name: Name of the PDK to which the reference file is added.
    :param ref_name: Name of the reference file (e.g., 'techlef', 'haadic', 'lib_spice').
    :param path_file: Path to the reference file.
    :param path_tech: Optional path to the techno.json file to update. If None, it will look for techno.json in the current directory and then in the data directory.
    """
    if path_tech is None:
        path_tech = DATA_DIR / "techno.json"
    process_d = _read_tech(path_tech)
    if pdk_name not in process_d.available_pdk():
        raise KeyError(f"{pdk_name} not found in techno.json")
    process_d[pdk_name][ref_name] = str(path_file)
    with open(path_tech, "w") as f:
        f.write(process_d.model_dump_json(indent=2, exclude_none=True))


def get_file(pdk_name: str, file_type: str) -> Path:
    """
    Get a configuration file for a given technology.

    :param Available_PDK pdk_name: selected technology (from Available_PDK).
    :param Handled_key file_type: software configuration files.
    :return Path: path to the requested files.
    """
    pdk = load_pdk(pdk_name)
    if file_type == "base_dir":
        if pdk_name == "mock":
            return DATA_DIR / "mockup_pdk"
        return PDK_INSTALL_DIR / pdk.base_dir
    return get_file(pdk_name, "base_dir") / Path(str(pdk[file_type]))


@functools.cache
def _read_tech(tech_file: Path) -> TechnoFile:
    """
    Read a JSON technology description file and return it as a dict.

    Args:
        tech_file: path to a JSON file describing one or more PDKs.

    Returns:
        Parsed JSON content as a TechnoList class.

    """
    return TechnoFile.model_validate_json(tech_file.read_text())
