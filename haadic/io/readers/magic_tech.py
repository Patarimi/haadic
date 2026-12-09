"""Magic tech file reader. Only support the GDSII section for now."""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class MagicTechLayer:
    """Represents a layer in the Magic tech file."""

    name: str
    alias: list[str]
    gdsii_layer: tuple[int, int]
    isport: bool


@dataclass
class MagicTech:
    """Contains the parsed layers information from the Magic tech file."""

    gdsii: list[MagicTechLayer]

    def __init__(self, tech_file: Path):
        """
        Parse the Magic tech file to extract layer information.

        :param tech_file: Path to the Magic tech file.
        """
        self.gdsii = []
        with open(tech_file, "r") as f:
            block = None
            layerinfo: dict[str, Any] = {}
            for line in f:
                match line.split():
                    case ["style", "gdsii"]:
                        block = "gdsii"
                    case ["end"] if block == "gdsii":
                        break
                    case ["layer", name, alias]:
                        layerinfo = {"name": name, "alias": alias.split(",")}
                    case ["layer", name]:
                        layerinfo = {"name": name, "alias": []}
                    case ["labels", _, isport]:
                        layerinfo["isport"] = isport == "port"
                    case ["calma", layer, dtype] if block == "gdsii":
                        if "isport" not in layerinfo:
                            layerinfo["isport"] = False
                        layerinfo["gdsii_layer"] = (int(layer), int(dtype))
                        self.gdsii.append(MagicTechLayer(**layerinfo))
                        layerinfo = {}
        logger.info(self.gdsii)

    def find_layer(self, *names: str) -> MagicTechLayer | None:
        """Find a GDSII layer by its Magic name or alias, ignoring case."""
        candidates = {name.casefold() for name in names}
        for layer in self.gdsii:
            if layer.name.casefold() in candidates:
                return layer
            aliases = {alias.casefold() for alias in layer.alias}
            if aliases.intersection(candidates):
                return layer
        return None
