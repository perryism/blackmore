"""Describe a Blackmore command tree as an OpenAPI 3 (Swagger) document."""
import inspect

from .fields import _fields
from .openai import _property, _tool_name

_RESULT = {
    "type": "object",
    "properties": {
        "output": {"type": "string", "description": "What the function printed, plus its return value as text."},
        "html": {"type": "string", "description": "Rendered HTML, when the presenter returned Html."},
        "error": {"type": "string", "description": "The exception, when the function raised."},
    },
}


def openapi_spec(title, functions, version="1.0.0"):
    """
    functions: {"math add": function}, as _collect returns.
    Returns the OpenAPI document as a dict: one POST /api/run/{name} operation per function,
    taking its arguments as a JSON body. A nested command "math add" is served as "math_add".
    """
    paths = {}
    for name, function in functions.items():
        fields = _fields(function)
        doc = inspect.getdoc(function) or ""
        schema = {"type": "object", "properties": {f["name"]: _property(f) for f in fields}}
        required = [f["name"] for f in fields if f["required"]]
        if required:
            schema["required"] = required
        paths[f"/api/run/{_tool_name(name)}"] = {
            "post": {
                "operationId": _tool_name(name),
                "summary": doc.split("\n", 1)[0] or name,
                "description": doc,
                "requestBody": {
                    "required": bool(required),
                    "content": {"application/json": {"schema": schema}},
                },
                "responses": {
                    "200": {
                        "description": "The function ran (or failed: see `error`).",
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Result"}}},
                    }
                },
            }
        }
    return {
        "openapi": "3.0.3",
        "info": {"title": title, "version": version},
        "paths": paths,
        "components": {"schemas": {"Result": _RESULT}},
    }
