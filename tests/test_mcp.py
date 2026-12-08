import io
import json

from blackmore import Blackmore, McpRunner
from enum import Enum


class Op(Enum):
    ADD = "ADD"
    SUB = "SUB"


def add(x: int, y: int):
    """Add two numbers"""
    print(x + y)


def calc(op: Op, x: int, y: int, loud: bool = True):
    return x + y if op == Op.ADD else x - y


def boom(x: int):
    raise RuntimeError("nope")


def talk(requests):
    stdin = io.StringIO("".join(json.dumps(r) + "\n" for r in requests))
    stdout = io.StringIO()
    Blackmore("T", [add, boom, Blackmore("Math", [calc])]).execute(runner=McpRunner(stdin, stdout))
    return [json.loads(line) for line in stdout.getvalue().splitlines()]


def call(name, **arguments):
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


def test_handshake_and_tools():
    replies = talk([
        {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    ])
    assert len(replies) == 2  # the notification gets no reply
    assert replies[0]["result"]["capabilities"] == {"tools": {}}
    tools = {t["name"]: t for t in replies[1]["result"]["tools"]}
    assert set(tools) == {"add", "boom", "math_calc"}
    assert tools["add"]["description"] == "Add two numbers"
    assert tools["add"]["inputSchema"]["required"] == ["x", "y"]
    calc_props = tools["math_calc"]["inputSchema"]["properties"]
    assert calc_props["op"]["enum"] == ["ADD", "SUB"]
    assert calc_props["loud"]["type"] == "boolean"
    assert tools["math_calc"]["inputSchema"]["required"] == ["op", "x", "y"]


def test_call_tool():
    replies = talk([
        call("add", x=3, y=26),
        call("math_calc", op="SUB", x=10, y=4),
        call("add", x="a", y=1),
        call("boom", x=1),
        call("missing"),
        {"jsonrpc": "2.0", "id": 2, "method": "nope"},
    ])
    text = lambda r: r["result"]["content"][0]["text"]
    assert text(replies[0]) == "29\n"  # print() is captured, not written into the protocol stream
    assert text(replies[1]) == "6\n"
    assert replies[2]["result"]["isError"] and "ValueError" in text(replies[2])
    assert replies[3]["result"]["isError"] and "nope" in text(replies[3])
    assert replies[4]["error"]["code"] == -32602
    assert replies[5]["error"]["code"] == -32601
