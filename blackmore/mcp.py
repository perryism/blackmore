"""
McpRunner: expose a Blackmore command tree as an MCP server over stdio (standard library only).

    blackmore.execute(runner=McpRunner())

Each function becomes a tool. Nested commands are named like "math_add".
"""
import json
import re
import sys
import traceback

from ._functions import _collect, _fields, invoke

_JSON_TYPES = {"str": "string", "int": "integer", "float": "number", "bool": "boolean"}
_DEFAULT_PROTOCOL = "2025-03-26"


class _MethodNotFound(Exception):
    pass


def _tool_name(name):
    # MCP tool names allow letters, digits, "_" and "-" only
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:64]


def _input_schema(function):
    properties, required = {}, []
    for f in _fields(function):
        prop = {"type": "string", "enum": f["choices"]} if f["type"] == "enum" else {"type": _JSON_TYPES[f["type"]]}
        if "default" in f:
            prop["default"] = f["default"]
        properties[f["name"]] = prop
        if f["required"]:
            required.append(f["name"])
    return {"type": "object", "properties": properties, "required": required}


class McpRunner:
    def __init__(self, stdin=None, stdout=None):
        self._stdin = stdin
        self._stdout = stdout

    def run(self, blackmore):
        from . import VERSION

        # Keep the real stdout for the protocol: functions' print() is captured while they run.
        stdin = self._stdin or sys.stdin
        stdout = self._stdout or sys.stdout

        functions = {_tool_name(n): f for n, f in _collect(blackmore).items()}
        tools = [
            {
                "name": name,
                "description": (f.__doc__ or "").strip() or name,
                "inputSchema": _input_schema(f),
            }
            for name, f in functions.items()
        ]

        def send(message):
            stdout.write(json.dumps(message) + "\n")
            stdout.flush()

        def call_tool(params):
            name = params.get("name")
            if name not in functions:
                raise ValueError(f"unknown tool: {name}")
            try:
                return {"content": [{"type": "text", "text": invoke(functions[name], params.get("arguments") or {})}]}
            except Exception as e:
                text = "".join(traceback.format_exception_only(type(e), e)).strip()
                return {"content": [{"type": "text", "text": text}], "isError": True}

        def handle(method, params):
            if method == "initialize":
                return {
                    "protocolVersion": params.get("protocolVersion") or _DEFAULT_PROTOCOL,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": blackmore.name, "version": VERSION},
                }
            if method == "ping":
                return {}
            if method == "tools/list":
                return {"tools": tools}
            if method == "tools/call":
                return call_tool(params)
            raise _MethodNotFound(method)

        for line in stdin:
            if not line.strip():
                continue
            try:
                request = json.loads(line)
            except ValueError:
                send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                continue
            if "id" not in request:
                continue  # notification, e.g. notifications/initialized: nothing to answer
            try:
                reply = {"result": handle(request.get("method"), request.get("params") or {})}
            except _MethodNotFound as e:
                reply = {"error": {"code": -32601, "message": f"method not found: {e}"}}
            except Exception as e:
                reply = {"error": {"code": -32602, "message": str(e)}}
            send({"jsonrpc": "2.0", "id": request["id"], **reply})
