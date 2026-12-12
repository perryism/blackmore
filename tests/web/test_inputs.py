import pytest


# --- the web input types are plain strings on the command line ---------------

import sys
from blackmore import Blackmore, DragDropPicture, TextArea


def run(monkeypatch, bm, *argv):
    monkeypatch.setattr(sys, "argv", ["prog", *argv])
    return bm.execute()


def show_picture(pic: DragDropPicture):
    return pic


def test_drag_drop_picture_is_a_str_on_the_cli(monkeypatch):
    result = run(monkeypatch, Blackmore("test", [show_picture]), "show_picture", "/Users/Pictures/cat.jpg")
    assert result == "/Users/Pictures/cat.jpg"
    assert isinstance(result, str) and isinstance(result, DragDropPicture)



def echo(text: TextArea):
    return text


def test_text_area_is_a_str_on_the_cli(monkeypatch):
    result = run(monkeypatch, Blackmore("test", [echo]), "echo", "hello")
    assert result == "hello" and isinstance(result, TextArea)


def sized(a: TextArea[10, 60], b: TextArea[4], c: TextArea):
    return a, b, c


def test_text_area_sizes():
    assert (TextArea.rows, TextArea.cols) == (6, None)
    assert (TextArea[10, 60].rows, TextArea[10, 60].cols) == (10, 60)
    assert (TextArea[4].rows, TextArea[4].cols) == (4, None)
    assert TextArea[10, 60] is TextArea[10, 60]
    assert issubclass(TextArea[10, 60], TextArea) and issubclass(TextArea[10, 60], str)
    for bad in (0, -1, "a", (1, 2, 3), 1.5):
        with pytest.raises(TypeError):
            TextArea[bad]


def test_sized_text_area_on_the_cli(monkeypatch):
    a, b, c = run(monkeypatch, Blackmore("test", [sized]), "sized", "x", "y", "z")
    assert (a, b, c) == ("x", "y", "z") and isinstance(a, TextArea[10, 60])
