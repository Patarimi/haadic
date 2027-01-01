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
    is_port: bool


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
            layer_info: dict[str, Any] = {}
            for line in f:
                match line.split():
                    case ["style", "gdsii"]:
                        block = "gdsii"
                    case ["end"] if block == "gdsii":
                        break
                    case ["layer", name, alias]:
                        layer_info = {"name": name, "alias": alias.split(",")}
                    case ["layer", name]:
                        layer_info = {"name": name, "alias": []}
                    case ["labels", _, is_port]:
                        layer_info["is_port"] = is_port == "port"
                    case ["calma", layer, dtype] if block == "gdsii":
                        if "is_port" not in layer_info:
                            layer_info["is_port"] = False
                        layer_info["gdsii_layer"] = (int(layer), int(dtype))
                        self.gdsii.append(MagicTechLayer(**layer_info))
                        layer_info = {}
        logger.debug(self.gdsii)

    def find_layer(self, name: str) -> MagicTechLayer | None:
        """Find a GDSII layer by its Magic name or alias, ignoring case."""
        normalized_name = name.casefold()
        named_layers = [
            layer for layer in self.gdsii if layer.name.casefold() == normalized_name
        ]
        matches = named_layers or [
            layer
            for layer in self.gdsii
            if any(alias.casefold() == normalized_name for alias in layer.alias)
        ]
        if not matches:
            return None

        gds_mappings = {layer.gdsii_layer for layer in matches}
        if len(gds_mappings) > 1:
            raise ValueError(
                f"Magic layer name {name!r} maps to multiple GDS layers: "
                f"{sorted(gds_mappings)}."
            )
        return matches[0]
