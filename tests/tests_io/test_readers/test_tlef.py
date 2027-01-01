import pytest

from haadic.core.techno import get_file, is_installed
from haadic.io.readers.tlef import Layer, get_metal, get_via, load_tlef

pytestmark = pytest.mark.skipif((not is_installed("mock")), reason="PDK not installed.")


@pytest.fixture
def mock_layer_stack():
    return get_file("mock", "techlef")


@pytest.mark.parametrize(
    "nbr, expected_layer",
    [
        (0, Layer(name="metal1", type="ROUTING", width=0.4, spacing=0)),
        (-1, Layer(name="pad", type="ROUTING")),
    ],
)
def test_load_tlef(nbr, expected_layer, mock_layer_stack):
    path = mock_layer_stack
    assert get_metal(nbr, path) == expected_layer


@pytest.mark.parametrize(
    "nbr, expected_layer",
    [
        (1, Layer(name="via1", type="CUT", width=0.4, enclosure=0.2, spacing=0.26)),
        (2, Layer(name="via2", type="CUT", width=0.4, enclosure=0.2, spacing=0.26)),
        (-1, Layer(name="opening", type="CUT")),
    ],
)
def test_get_via(nbr, expected_layer, mock_layer_stack):
    path = mock_layer_stack
    assert get_via(nbr, path) == expected_layer


def test_load_tlef_properties(mock_layer_stack):
    path = mock_layer_stack
    layers = load_tlef(path)
    assert layers.layers[3].width == 0.3
    assert layers.unit == 5e-9
    with pytest.raises(IndexError):
        get_metal(99, path)


def test_load_tlef_spacingtable(tmp_path):
    path = tmp_path / "spacing.tlef"
    path.write_text(
        """
LAYER li1
    TYPE ROUTING ;
    WIDTH 0.17 ;
    SPACINGTABLE
        PARALLELRUNLENGTH 0
        WIDTH 0 0.17 ;
END li1
""",
        encoding="utf-8",
    )

    layer = load_tlef(path).layers[0]

    assert layer.spacing == 0.17
