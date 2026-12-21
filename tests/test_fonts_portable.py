import os

import pytest

from utils import subtitle_style
from utils.common import StudioError


def test_segoe_maps_to_platform_default():
    expected = "Segoe UI" if os.name == "nt" else subtitle_style.DEFAULT_FONT
    assert subtitle_style.validate_style({"font_name": "Segoe UI"})["font_name"] == expected
    assert subtitle_style.validate_style({"font_name": "Arial"})["font_name"] == "Arial"


def test_default_font_resolves_on_this_machine():
    path, _ = subtitle_style.resolve_font(subtitle_style.DEFAULT_FONT)
    assert path.is_file()


def test_unix_lookup_prefers_bold_face(monkeypatch, tmp_path):
    index = (("Arial", "Regular", str(tmp_path / "Arial.ttf")), ("Arial", "Bold", str(tmp_path / "Arial Bold.ttf")),
             ("Arial Narrow", "Bold", str(tmp_path / "Arial Narrow Bold.ttf")), ("Tahoma", "Regular", str(tmp_path / "Tahoma.ttf")))
    monkeypatch.setattr(subtitle_style, "_unix_font_index", lambda: index)
    assert subtitle_style._resolve_unix_font("Arial") == (tmp_path / "Arial Bold.ttf", True)
    assert subtitle_style._resolve_unix_font("tahoma") == (tmp_path / "Tahoma.ttf", False)
    with pytest.raises(StudioError):
        subtitle_style._resolve_unix_font("Segoe UI")
