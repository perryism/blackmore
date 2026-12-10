import enum
import sys

import pytest

from blackmore import Blackmore, parser


def run(monkeypatch, bm, *argv):
    monkeypatch.setattr(sys, "argv", ["prog", *argv])
    return bm.execute()


# --- bool arguments ---------------------------------------------------------

def foo(y: bool):
    return 1 if y else 2


@pytest.mark.parametrize("value,expected", [
    ("True", 1),
    ("true", 1),
    ("False", 2),
    ("false", 2),
])
def test_bool_positional(monkeypatch, value, expected):
    assert run(monkeypatch, Blackmore("test", [foo]), "foo", value) == expected


@pytest.mark.parametrize("value", ["maybe", "1", "0", "TRUE", "yes", ""])
def test_bool_invalid_value_is_rejected(monkeypatch, capsys, value):
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, Blackmore("test", [foo]), "foo", value)
    assert exc.value.code == 2
    assert "invalid bool value" in capsys.readouterr().err


def bool_default(flag: bool = False):
    return flag


def test_bool_optional_flag(monkeypatch):
    bm = Blackmore("test", [bool_default])
    assert run(monkeypatch, bm, "bool_default", "--flag", "true") is True
    assert run(monkeypatch, bm, "bool_default", "--flag", "false") is False


def test_bool_optional_flag_default(monkeypatch):
    assert run(monkeypatch, Blackmore("test", [bool_default]), "bool_default") is False


# --- other types ------------------------------------------------------------

def add(a: int, b: int):
    return a + b


def test_int_args(monkeypatch):
    assert run(monkeypatch, Blackmore("test", [add]), "add", "2", "3") == 5


def greet(name: str, times: int = 1):
    return name * times


def test_str_and_optional_default(monkeypatch):
    bm = Blackmore("test", [greet])
    assert run(monkeypatch, bm, "greet", "hi") == "hi"
    assert run(monkeypatch, bm, "greet", "hi", "--times", "3") == "hihihi"


class Color(enum.Enum):
    red = 1
    blue = 2


def paint(color: Color):
    return color


@pytest.mark.xfail(strict=True, reason="execute() lacks a `continue` after the enum branch, so the "
                   "converted member is overwritten by the raw string")
def test_enum_arg(monkeypatch):
    assert run(monkeypatch, Blackmore("test", [paint]), "paint", "blue") is Color.blue


def test_enum_invalid_choice(monkeypatch):
    with pytest.raises(SystemExit):
        run(monkeypatch, Blackmore("test", [paint]), "paint", "green")


async def async_add(a: int, b: int):
    return a + b


def test_async_function(monkeypatch):
    assert run(monkeypatch, Blackmore("test", [async_add]), "async_add", "1", "2") == 3


# --- command selection / validation ----------------------------------------

def test_unknown_command(monkeypatch):
    with pytest.raises(SystemExit):
        run(monkeypatch, Blackmore("test", [foo]), "nope")


def unannotated(x):
    return x


def test_unannotated_function_is_excluded():
    bm = Blackmore("test", [unannotated, foo])
    assert "unannotated" not in bm.functions
    assert "foo" in bm.functions


def test_validation_can_be_disabled(monkeypatch):
    monkeypatch.setenv("BLACKMORE_VALIDATE", "0")
    assert "unannotated" in Blackmore("test", [unannotated]).functions


def test_subcommand(monkeypatch):
    sub = Blackmore("sub", [add])
    bm = Blackmore("test", [sub])
    assert run(monkeypatch, bm, "sub", "add", "2", "3") == 5


def test_name_is_lowercased():
    assert Blackmore("MyApp", [foo]).__name__ == "myapp"


# --- parser decorator -------------------------------------------------------

@pytest.mark.xfail(strict=True, raises=KeyError, reason="execute() calls functions positionally but the "
                   "parser wrapper only reads keyword arguments")
def test_parser_decorator(monkeypatch):
    @parser(n=lambda s: int(s) * 2)
    def double(n):
        return n

    assert run(monkeypatch, Blackmore("test", [double]), "double", "4") == 8


# --- str subclasses ---------------------------------------------------------

from blackmore import DragDropPicture


def show_picture(pic: DragDropPicture):
    return pic


def test_drag_drop_picture_is_a_str_on_the_cli(monkeypatch):
    result = run(monkeypatch, Blackmore("test", [show_picture]), "show_picture", "/Users/Pictures/cat.jpg")
    assert result == "/Users/Pictures/cat.jpg"
    assert isinstance(result, str) and isinstance(result, DragDropPicture)


from blackmore import TextArea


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
