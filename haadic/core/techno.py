"""Module for managing technology files and PDK installations in the haadic design flow."""

import functools
import logging
import os
import tarfile
import urllib.request
import zipfile
from os.path import isdir
from pathlib import Path
from subprocess import run
from typing import Literal, get_args

from cyclopts import App
from pydantic import RootModel
from rich import print
from rich.console import Console
from rich.table import Table

from haadic._config import DATA_DIR

logger = logging.getLogger(__name__)
console = Console(stderr=True)
pkd_app = App("pdk", help="Manage the PDKs")

"""PATHS: define search paths for techno.json and design.json"""
PATHS = [DATA_DIR / "techno.json", Path(os.getcwd()) / "design.json"]
"""Available_PDK: Define the list of supported PDKs. This can be extended by adding entries in techno.json and design.json files."""
Available_PDK = Literal["sky130", "gf180mcu", "asap7"]
"""Handled_key: Define the keys that are handled in the PDK configuration."""
Handled_key = Literal[
    "base_dir",
    "techlef",
    "haadic",
    "lib_spice",
    "layermap",
    "magic_rc",
    "magic_tech",
    "ekv_model",
    "source_url",
    "version",
    "process",
    "section",
]
PDK_INSTALL_DIR = Path(
    os.getenv("PDK_ROOT") or os.path.join(os.path.expanduser("~"), ".ciel")
)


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
def install(pdk_name: Available_PDK):
    """
    Install the _pdk_name_ technology in its default location.

    :param Available_PDK pdk_name: name of the PDK to be installed.
    """
    base_install = Path(PDK_INSTALL_DIR)
    tech = load_pdk(pdk_name)
    base_url = tech["source_url"]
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
            tech["version"],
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
    ext = ".zip" if ".zip" in base_url else ".tar.bz2"
    file_name = (base_install / pdk_name).with_suffix(ext)
    logger.info(f"download complete, file available at {file_name}")
    urllib.request.urlretrieve(base_url, file_name)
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
    process_d = list_pdk()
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


def list_pdk():
    """
    Return a list of PDK names discovered in configured PATHS.

    Scans `PATHS` for JSON entries and aggregates available PDK keys.
    """
    process_l = []
    for path in PATHS:
        if os.path.isfile(path):
            process_d = _read_tech(path)
            process_l += list(process_d.root.keys())
    return process_l


def is_installed(pdk_name: Available_PDK | Literal["mock"]) -> bool:
    """Check if a PDK is installed."""
    return isdir(get_file(pdk_name, "base_dir"))


@functools.cache
def load_pdk(pdk_name: Available_PDK, path: str | None = None) -> PDKConfig:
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
        if pdk_name in tech.root:
            return tech[pdk_name]
    raise KeyError(f"{pdk_name} not found in {path} or local design.json")


def add_reference(
    pdk_name: Available_PDK,
    ref_name: Handled_key,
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
    if pdk_name not in process_d.root:
        raise KeyError(f"{pdk_name} not found in techno.json")
    process_d[pdk_name][ref_name] = str(path_file)
    with open(path_tech, "w") as f:
        f.write(process_d.model_dump_json())


def get_file(pdk_name: Available_PDK | Literal["mock"], file_type: Handled_key) -> Path:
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
        return PDK_INSTALL_DIR / pdk["base_dir"]
    return get_file(pdk_name, "base_dir") / Path(pdk[file_type])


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
