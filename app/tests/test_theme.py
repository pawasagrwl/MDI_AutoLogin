"""Tests for the dashboard color palette in ui/theme.py."""
import re
from unittest.mock import patch

from ui.theme import LEVEL_COLORS, MUTED_TEXT, SURFACE, TILE, set_dark_mode

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def test_every_level_has_all_keys_light_and_dark():
    assert set(LEVEL_COLORS) == {"green", "amber", "red", "grey"}
    for level, colors in LEVEL_COLORS.items():
        assert set(colors) == {"fill", "text", "subtext", "bar"}, level
        for pair in colors.values():
            assert isinstance(pair, tuple) and len(pair) == 2


def test_colors_are_hex():
    pairs = [p for c in LEVEL_COLORS.values() for p in c.values()] + [SURFACE, TILE, MUTED_TEXT]
    for light, dark in pairs:
        assert HEX.match(light) and HEX.match(dark), (light, dark)


def test_dark_values_match_mockup():
    assert LEVEL_COLORS["green"]["fill"][1] == "#1f5130"
    assert LEVEL_COLORS["green"]["bar"][1] == "#639922"
    assert SURFACE[1] == "#17181a" and TILE[1] == "#202124" and MUTED_TEXT[1] == "#9a9a96"


def test_set_dark_mode_calls_ctk():
    with patch("customtkinter.set_appearance_mode") as m:
        set_dark_mode(True)
        set_dark_mode(False)
    assert [c.args[0] for c in m.call_args_list] == ["dark", "light"]
