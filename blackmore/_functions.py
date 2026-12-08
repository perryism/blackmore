"""
Helpers shared by the runners (WebRunner, McpRunner): flatten a Blackmore tree,
describe each function's parameters, and call a function with already-parsed values.
"""
import asyncio
import contextlib
import enum
import inspect
import io
import types
import typing


def _unwrap(annotation):
    """Return (base type, optional?, callable-metadata-or-None) for an annotation."""
    injected = None
    if hasattr(annotation, "__metadata__"):
        meta = annotation.__metadata__[0]
        injected = meta if callable(meta) else None
        annotation = annotation.__origin__
    optional = False
    # Optional[X] / Union[X, None], and X | None on Python 3.10+
    if typing.get_origin(annotation) in (typing.Union, getattr(types, "UnionType", typing.Union)):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        optional = len(args) != len(typing.get_args(annotation))
        if len(args) == 1:
            annotation = args[0]
    return annotation, optional, injected


def _collect(blackmore, prefix=""):
    """Flatten nested Blackmore objects into {"math add": function}."""
    found = {}
    for name, f in blackmore.functions.items():
        found[prefix + name] = f
    for name, sub in blackmore.subcommands.items():
        found.update(_collect(sub, f"{prefix}{name} "))
    return found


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
        fields.append(field)
    return fields


def _call(function, values):
    try:
        hints = typing.get_type_hints(function, include_extras=True)
    except Exception:
        hints = {}
    kwargs = {}
    for name, p in inspect.signature(function).parameters.items():
        base, optional, injected = _unwrap(hints.get(name, p.annotation))
        if injected:
            kwargs[name] = injected()
            continue
        raw = values.get(name)
        if raw is None or raw == "":
            if p.default is not inspect.Parameter.empty:
                continue  # left out (optional box unchecked): the function's own default applies
            if optional:
                kwargs[name] = None
            else:
                raise ValueError(f"{name} is required")
        elif base is bool:
            kwargs[name] = raw if isinstance(raw, bool) else str(raw).lower() == "true"
        elif isinstance(base, type) and issubclass(base, enum.Enum):
            kwargs[name] = base[raw]
        elif base in (int, float):
            kwargs[name] = base(raw)
        elif isinstance(base, type) and issubclass(base, str):
            kwargs[name] = base(raw)  # str, or a str subclass such as DragDropPicture
        else:
            kwargs[name] = raw

    if inspect.iscoroutinefunction(function):
        return asyncio.run(function(**kwargs))
    return function(**kwargs)

def run_captured(function, values):
    """
    Call function and return (what it printed, its return value).
    stdout is redirected for the duration of the call, so calls must not run concurrently.
    """
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = _call(function, values)
    return out.getvalue(), result

def invoke(function, values):
    """
    Call function and return what it printed plus its return value (if any) as text.
    stdout is redirected for the duration of the call, so it must not run concurrently.
    """
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = _call(function, values)
    text = out.getvalue()
    if result is not None:
        text += f"{result}\n"
    return text

