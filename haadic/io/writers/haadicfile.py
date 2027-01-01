"""Dataclass for haadic process information."""

import json
import logging
from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Self, override

from klayout.db import LayerInfo

from haadic._config import DATA_DIR
from haadic.core.techno import (
    MagicLayerConfig,
    MagicLayerRole,
    add_reference,
    get_file,
    load_pdk,
)
from haadic.io.readers.layermap import load_map
from haadic.io.readers.magic_tech import MagicTech, MagicTechLayer
from haadic.io.readers.tlef import load_tlef

logger = logging.getLogger(__name__)

MAGIC_LAYER_ATTRIBUTES = {
    "gate": "_gate",
    "active": "_active",
    "nwell": "_nwell",
    "pwell": "_pwell",
    "nplus": "_nplus",
    "pplus": "_pplus",
}


@dataclass
class Layer:
    """
    Layer class to store layer information.

    :param layer: layer number in the GDS file.
    :param datatype: datatype number in the GDS file.
    :param name: name of the layer (e.g., "M1", "V1", "Pwell").
    :param width: minimum width of the layer (for routing layers).
    :param spacing: minimum spacing of the layer (for routing layers).
    :param _pin: datatype number for the pin layer (if different from the drawing layer).
    """

    layer: int
    datatype: int = 0
    name: str = ""
    width: float = 0
    spacing: float = 0
    _pin: int = 0

    def __post_init__(self) -> Self:
        """Ensure that the name is stored in lowercase."""
        self.name = self.name.casefold()
        return self

    @override
    def __str__(self):
        r"""Get a string representation of the layer, in the format \"name: layer/datatype\"."""
        pin_info = f" (pin: {self._pin})" if self._pin != 0 else ""
        return f"{self.name.capitalize()}: {self.layer}/{self.datatype}{pin_info}"

    @property
    def map(self):
        """Get a dictionary representation of the layer, with keys 'layer' and 'datatype'."""
        return {"layer": self.layer, "datatype": self.datatype}

    @property
    def drawing(self) -> LayerInfo:
        """Get the kdb.LayerInfo corresponding to the drawing layer."""
        return LayerInfo(self.layer, self.datatype)

    @property
    def pin(self) -> LayerInfo:
        """Get the kdb.LayerInfo corresponding to the pin layer."""
        return LayerInfo(self.layer, self._pin)

    @property
    def pitch(self) -> float:
        """Get the minimum pitch of the layer, which is the sum of the width and the spacing."""
        return self.width + self.spacing


@dataclass
class ViaLayer(Layer):
    """
    ViaLayer class to store via layer information. Inherits from Layer.

    :param between: tuple of the two metal layers between which the via is located. The metal layers are represented by their index in the LayerStack (starting from 1 for the first metal layer, 0 for the gate layer).
    :param enclosure: enclosure of the via layer (can be a single value or a tuple of the enclosure on the lower and upper metal layers).
    """

    between: tuple[int, int] = (0, 0)
    enclosure: float | tuple[float, float] = 0

    def __post_init__(self) -> Self:
        """Ensure that the between attribute is a tuple of two integers and the enclosure attribute is a tuple of two floats."""
        if isinstance(self.between, int):
            self.between = (self.between, self.between)
        if isinstance(self.between, list):
            self.between = tuple(self.between)
        Layer.__post_init__(self)
        return self

    @override
    def __str__(self):
        r"""Get a string representation of the via layer, in the format \"name: layer/datatype between metal layers\"."""
        metal_layers = f"{self.between[0]}-{self.between[1]}"
        return f"{Layer.__str__(self)} (between {metal_layers})"


def default_layer():
    """Return a default layer with layer number 0 and name 'NotFound'."""
    return Layer(0, name="Not_Found")


def _resolve_magic_layers(
    magic_tech: MagicTech,
    config: MagicLayerConfig,
    role: str,
    path: Path,
) -> tuple[MagicTechLayer, MagicTechLayer | None]:
    """Resolve configured drawing and pin layers and verify their GDS mapping."""
    drawing = magic_tech.find_layer(config.layer)
    if drawing is None:
        raise ValueError(
            f"Magic layer {config.layer!r} configured for role {role!r} was not "
            f"found in {path}."
        )

    pin = None
    if config.pin is not None:
        pin = magic_tech.find_layer(config.pin)
        if pin is None:
            raise ValueError(
                f"Magic pin layer {config.pin!r} configured for role "
                f"{role!r} was not found in {path}."
            )
        if pin.gdsii_layer[0] != drawing.gdsii_layer[0]:
            raise ValueError(
                f"Magic pin layer {config.pin!r} for role {role!r} uses "
                f"GDS layer {pin.gdsii_layer[0]}, expected {drawing.gdsii_layer[0]}."
            )
    return drawing, pin


@dataclass
class LayerStack:
    """
    LayerStack class to store the layer stack information of a PDK.

    :param techno: name of the PDK technology (e.g., "sky130").
    :param grid: grid size of the technology (in meters).
    :param use_json: if True, load the layer stack from a JSON file.
    """

    techno: str
    grid: float = 1e-9
    use_json: bool = True

    _stack: list[Layer] = field(default_factory=list)
    _via_list: list[ViaLayer] = field(default_factory=list)
    _pad: Layer = field(init=False)
    _gate: Layer = field(default_factory=default_layer)
    _nplus: Layer = field(default_factory=default_layer)
    _pplus: Layer = field(default_factory=default_layer)
    _nwell: Layer = field(default_factory=default_layer)
    _pwell: Layer = field(default_factory=default_layer)
    _active: Layer = field(default_factory=default_layer)

    def __post_init__(self):
        """Initialize the LayerStack by loading the technology information from the techno.json file."""
        if self.use_json and get_file(self.techno, "haadic").is_file():
            path_json = get_file(self.techno, "haadic")
            self.load_from_json(path_json)
            logger.debug(f"LayerStack loaded from {path_json}")
        else:
            path = get_file(self.techno, "techlef")
            self.load_from_tlef(path)
            path_map = get_file(self.techno, "layermap")
            if path_map.is_file():
                self.load_from_layermap(path_map)
        self.apply_patch()
        pdk = load_pdk(self.techno)
        path_tech = get_file(self.techno, "magic_tech")
        self.load_from_magic_tech(path_tech, pdk.magic_layers)
        path_json = get_file(self.techno, "base_dir") / f"{self.techno}.json"
        if self.use_json and not path_json.is_file():
            add_reference(self.techno, "haadic", Path(f"{self.techno}.json"))
            self.export_to_json(path_json)
            logger.info(f"LayerStack exported to {path_json}")

    def __len__(self):
        """Return the number of routing layers in the stack."""
        return len(self._stack)

    def get_metal_layer(self, num: int) -> Layer:
        """
        Get the Layer object corresponding to the metal layer level.

        :param num: metal layer level (starting from 1 for the first metal layer, 0 for the gate layer, and negative values for counting from the top layer).
        :return: the Layer object corresponding to the requested metal layer level.
        """
        return self._gate if num == 0 else self._stack[num - 1 if num > 0 else num]

    def get_layer_index(self, layer: int, datatype: int = 0) -> int:
        """
        Get the index of a layer in the stack.

        :param layer: layer number.
        :param datatype: datatype of the layer.
        :return: the index of the layer in the stack.
        """
        if layer == self._gate.layer and datatype == self._gate.datatype:
            return 0
        for i, lyr in enumerate(self._stack):
            if lyr.layer == layer and lyr.datatype == datatype:
                return i + 1
        for i, vlyr in enumerate(self._via_list):
            if vlyr.layer == layer and vlyr.datatype == datatype:
                return i + 1
        raise ValueError(
            f"Layer {layer}/{datatype} not found in the metal or via layers.\n"
            + " - ".join(f"{lyr}" for lyr in self._stack + self._via_list)
        )

    def get_pad_layer(self) -> Layer:
        """Get the Layer object corresponding to the pad layer."""
        return self._pad

    def get_gate_layer(self) -> Layer:
        """Get the Layer object corresponding to the gate layer."""
        return self._gate

    def get_via_layer(self, num: int) -> ViaLayer:
        """
        Get the ViaLayer object corresponding to the via layer between the metal layer num and num+1.

        :param num: metal layer level (starting from 1 for the first metal layer, 0 for the gate layer, and negative values for counting from the top layer).
        :return: the ViaLayer object corresponding to the requested via layer.
        """
        if num < 0:
            num = len(self._stack) + num + 1
        for vlyr in self._via_list:
            if vlyr.between[0] == num:
                return vlyr
        raise IndexError(f"No via layer found for metal layer {num}.")

    def layers_from_to(self, start: int, end: int) -> list[int]:
        """
        Get the list of layer indices in the stack between the metal layers start and end (inclusive).

        :param start: starting metal layer level (starting from 1 for the first metal layer, 0 for the gate layer, and negative values for counting from the top layer).
        :param end: ending metal layer level (starting from 1 for the first metal layer, 0 for the gate layer, and negative values for counting from the top layer).
        :return: the list of layer indices in the stack between the requested metal layers.
        """
        if start < 0:
            start = len(self._stack) + start + 1
        if end < 0:
            end = len(self._stack) + end + 1
        return list(range(start, end + 1))

    def search_layer(self, layer: int, datatype: int) -> Layer:
        """
        Search for a layer in the stack based on its layer and datatype.

        :param layer: The layer index.
        :param datatype: The datatype.
        :return: The corresponding Layer object.
        """
        for lyr in self.next():
            if lyr.layer == layer and datatype in (lyr.datatype, lyr._pin):
                return lyr
        raise ValueError(
            f"Layer {layer}/{datatype} not found in LayerStack.\n"
            + " - ".join(f"{lyr}" for lyr in self.next())
        )

    def next(self) -> Generator[Layer, None, None]:
        """Iterate over the routing layers in the stack."""
        yield self._gate
        yield from self._stack
        yield from self._via_list
        yield self._pad
        yield self._nplus
        yield self._pplus
        yield self._nwell
        yield self._pwell
        yield self._active

    def apply_patch(self):
        """
        Apply a patch file to the techno.json file.

        The patch file is a json file that contains the modifications to be applied to the techno.json file.
        """
        patch_file = DATA_DIR / "patches" / f"{self.techno}.json"
        if not Path(patch_file).is_file():
            logger.warning(f"No patch file found at {patch_file}.")
            return
        self.load_from_json(patch_file)
        logger.debug(f"Patch file {patch_file} applied to LayerStack.")

    def load_from_json(self, path_json: Path | str):
        """Load the layer stack information from a JSON file."""
        with open(path_json, "r") as f:
            data = json.load(f)
            for key in fields(self):
                if key.name in data:
                    if key.type is Layer:
                        self.__setattr__(key.name, Layer(**data.get(key.name)))
                    else:
                        self.__setattr__(key.name, data.get(key.name))
            if data.get("_stack") is not None:
                self._stack = [Layer(**lyr) for lyr in data.get("_stack", [])]
            if data.get("_via_list") is not None:
                self._via_list = []
                self._via_list.extend(
                    ViaLayer(**lyr) for lyr in data.get("_via_list", [])
                )

    def load_from_tlef(self, path: Path):
        """Load the layer stack information from a TLEF file."""
        t_stack = load_tlef(path)
        self.grid = t_stack.unit
        for layer in t_stack.layers:
            if layer.type == "ROUTING":
                lyr = Layer(
                    layer=0,
                    name=layer.name,
                    width=layer.width,
                    spacing=layer.spacing,
                )
                self._stack.append(lyr)
            elif layer.type == "CUT":
                lyr = ViaLayer(
                    layer=0,
                    name=layer.name,
                    width=layer.width,
                    spacing=layer.spacing,
                    enclosure=layer.enclosure,
                    between=(len(self._stack), len(self._stack) + 1),
                )
                self._via_list.append(lyr)
            elif layer.type == "MASTERSLICE" and self._gate == default_layer():
                self._gate.name = layer.name
            elif layer.type == "PWELL":
                self._pwell.name = layer.name
            elif layer.type == "NWELL":
                self._nwell.name = layer.name
            else:
                logger.error(f"Unknown layer type: {layer}")

        if self._stack[-1].name[0] in ("m", "v") or isinstance(
            self._stack[-1], ViaLayer
        ):
            logger.warning("No Pad layer detected")
            logger.debug("".join("\t" + lyr.name for lyr in self._stack))
            self._pad = default_layer()
        else:
            self._pad = self._stack.pop(-1)
            logger.debug(f"{self._pad.name} set as Pad layer")
        logger.info("metal stack: " + "".join(f"\t{lyr.name}" for lyr in self._stack))
        logger.info("via stack: " + "".join(f"\t{lyr.name}" for lyr in self._via_list))
        logger.info(f"gate: {self._gate.name} - pad: {self._pad.name}")

    def load_from_magic_tech(
        self,
        path: Path,
        layer_names: Mapping[MagicLayerRole, MagicLayerConfig],
    ) -> None:
        """Load explicitly configured transistor-layer GDS mappings from Magic."""
        if not layer_names:
            raise ValueError("Magic layer configuration must not be empty.")

        magic_tech = MagicTech(path)
        for role, raw_config in layer_names.items():
            attribute = MAGIC_LAYER_ATTRIBUTES.get(role)
            if attribute is None:
                raise ValueError(
                    f"Unknown Magic layer role {role!r} configured for {self.techno}."
                )
            drawing, pin = _resolve_magic_layers(magic_tech, raw_config, role, path)

            layer = getattr(self, attribute)
            layer.layer, layer.datatype = drawing.gdsii_layer
            if layer.name.casefold() in ("", "not_found"):
                layer.name = drawing.name.lower()
            if pin is not None:
                layer._pin = pin.gdsii_layer[1]

    def load_from_layermap(self, path: Path):
        """Load the layer numbers for GDSSI export from a layer map file."""
        layer_info = Layer(0)
        for i in range(len(self._stack)):
            try:
                layer_info = get_info_from_layermap(
                    self._stack[i].name,
                    ["drawing", "net"],
                    path,
                    ["pin", "lefpin"],
                )
            except KeyError as e:
                logger.warning(f"{e}")
            self._stack[i].layer = layer_info.layer
            self._stack[i].datatype = layer_info.datatype
            self._stack[i]._pin = layer_info._pin
        for i in range(len(self._via_list)):
            try:
                layer_info = get_info_from_layermap(
                    self._via_list[i].name, ["drawing", "net", "via"], path
                )
            except KeyError as e:
                logger.warning(f"{e}")
            self._via_list[i].layer = layer_info.layer
            self._via_list[i].datatype = layer_info.datatype

    def export_to_json(self, path_json: Path) -> None:
        """Export the layer stack information to a JSON file."""
        with open(path_json, "w") as f:
            json.dump(self, fp=f, default=lambda dc: dc.__dict__, indent=2)


def get_info_from_layermap(
    layer_name: str,
    valid_drawing_types: Sequence[str],
    path: Path,
    valid_pin_types: Sequence[str] | None = None,
) -> Layer:
    """
    Load the layer stack information from a layer map file.

    :param layer_name: name of the layer to load from the layer map file.
    :param valid_drawing_types: list of valid drawing types (e.g., "drawing", "pin", "net", "lefpin", "via").
    :param path: path to the layer map file.
    :param valid_pin_types: list of valid pin types (e.g., "pin", "lefpin").
    :return: Layer object corresponding to the requested layer name.
    """
    if valid_pin_types is None:
        valid_pin_types = []
    layers_map = load_map(path)
    keys = list(layers_map)
    layer_name = layer_name.lower()
    if layer_name not in keys:
        raise KeyError(
            f"Layer {layer_name} not found in layer map file. Available layers are: {keys}."
        )
    lyr = Layer(layer=0, name=layer_name)
    dtypes = layers_map[layer_name].types
    for dtype in valid_drawing_types:
        for key in dtypes:
            if dtype.lower() in dtypes[key]:
                lyr.layer = layers_map[layer_name].layer
                lyr.datatype = key
                continue
    for dtype in valid_pin_types:
        for key in dtypes:
            if dtype.lower() in dtypes[key]:
                lyr._pin = key
    if lyr.layer == 0:
        raise KeyError(
            f"No valid type found for layer {layer_name}. Available types are: {dtypes}."
        )
    return lyr


if __name__ == "__main__":
    # Example usage of the LayerStack class
    stack = LayerStack(techno="gf180mcu", use_json=False)
    print(f"Grid size: {stack.grid}")
    print(f"Gate layer: {stack.get_gate_layer()}")
    print(f"Pad layer: {stack.get_pad_layer()}")
    for i in range(len(stack)):
        print(f"Metal layer {i + 1}: {stack.get_metal_layer(i + 1)}")
    for i in range(len(stack._via_list)):
        print(f"Via layer {i}: {stack.get_via_layer(i)}")
