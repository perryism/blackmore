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

class Path(str):
    pass


def where(p: Path):
    return p


def test_str_subclass_is_read_like_a_str(monkeypatch):
    result = run(monkeypatch, Blackmore("test", [where]), "where", "/Users/Pictures/cat.jpg")
    assert result == "/Users/Pictures/cat.jpg"
    assert isinstance(result, Path)  # the function gets the type it annotated


# --- decorator registration -------------------------------------------------

def test_decorator_registers_commands(monkeypatch):
    math = Blackmore("math")

    @math
    def add(x: int, y: int) -> int:
        return x + y

    @math
    def subtract(x: int, y: int) -> int:
        return x - y

    assert add(1, 2) == 3  # decorated function is untouched
    assert run(monkeypatch, math, "add", "5", "3") == 8
    assert run(monkeypatch, math, "subtract", "5", "3") == 2


def test_decorator_with_subcommand(monkeypatch):
    math = Blackmore("math")

    @math
    def add(x: int, y: int):
        return x + y

    root = Blackmore("root", [math])
    assert run(monkeypatch, root, "math", "add", "1", "2") == 3


def test_decorator_rejects_unannotated_function():
    bm = Blackmore("test")
    with pytest.raises(TypeError):
        @bm
        def bad(x):
            ...
