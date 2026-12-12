"""Describe a function's parameters as web form fields."""
import enum
import inspect
import typing

from .._functions import _unwrap
from .inputs import DragDropPicture, TextArea


def _fields(function):
    try:
        hints = typing.get_type_hints(function, include_extras=True)
    except Exception:
        hints = {}
    fields = []
    for name, p in inspect.signature(function).parameters.items():
        base, optional, injected = _unwrap(hints.get(name, p.annotation))
        if injected:
            continue  # filled in server side, same as the CLI does
        field = {"name": name, "type": "str", "required": not optional}
        if p.default is not inspect.Parameter.empty:
            field["required"] = False
            field["default"] = p.default.name if isinstance(p.default, enum.Enum) else p.default
        if isinstance(base, type) and issubclass(base, enum.Enum):
            field["type"], field["choices"] = "enum", list(base.__members__)
        elif base is bool:
            field["type"] = "bool"
        elif base in (int, float):
            field["type"] = base.__name__
        elif isinstance(base, type) and issubclass(base, DragDropPicture):
            field["type"] = "picture"
        elif isinstance(base, type) and issubclass(base, TextArea):
            field["type"], field["rows"], field["cols"] = "textarea", base.rows, base.cols
        fields.append(field)
    return fields
