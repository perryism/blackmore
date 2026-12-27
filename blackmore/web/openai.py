"""Describe a Blackmore command tree as OpenAI function-calling tools."""
import inspect
import re

from .fields import _fields

_JSON_TYPES = {"str": "string", "int": "integer", "float": "number", "bool": "boolean"}


def _tool_name(name):
    """OpenAI names only allow letters, digits, _ and -, so "math add" becomes "math_add"."""
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:64]


def _property(field):
    kind = field["type"]
    prop = {"type": _JSON_TYPES.get(kind, "string")}
    if kind == "enum":
        prop["enum"] = field["choices"]  # the member names, which is what the runner takes
    elif kind == "picture":
        prop["description"] = "Path of a picture or video file on the server."
    if "default" in field and field["default"] is not None:
        prop["default"] = field["default"]
    return prop


def openai_tools(functions):
    """
    functions: {"math add": function}, as _collect returns.
    Returns the list to pass as `tools=` to the OpenAI API, plus {tool name: function name}
    so a tool call can be traced back to the function it asks for.
    """
    tools, names = [], {}
    for name, function in functions.items():
        fields = _fields(function)
        tool = _tool_name(name)
        names[tool] = name
        tools.append({
            "type": "function",
            "function": {
                "name": tool,
                "description": inspect.getdoc(function) or "",
                "parameters": {
                    "type": "object",
                    "properties": {f["name"]: _property(f) for f in fields},
                    "required": [f["name"] for f in fields if f["required"]],
                },
            },
        })
    return tools, names
