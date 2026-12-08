import json
import threading
import time
import urllib.request
from enum import Enum

from blackmore import Blackmore, WebRunner


class Op(Enum):
    ADD = "ADD"
    SUB = "SUB"


def add(x: int, y: int):
    print(x + y)


def calc(op: Op, x: int, y: int):
    return x + y if op == Op.ADD else x - y


def _post(port, name, body):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/run/{name}", json.dumps(body).encode())
    return json.load(urllib.request.urlopen(req))


def test_web_runner():
    port = 3399
    app = Blackmore("T", [add, Blackmore("Math", [calc])])
    threading.Thread(target=app.execute, kwargs={"runner": WebRunner(port=port)}, daemon=True).start()
    time.sleep(0.3)

    schema = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/functions"))
    assert [f["name"] for f in schema["functions"]] == ["add", "math calc"]
    assert _post(port, "add", {"x": "3", "y": "26"}) == {"output": "29\n"}
    assert _post(port, "math%20calc", {"op": "SUB", "x": "10", "y": "4"}) == {"output": "6\n"}
    assert "ValueError" in _post(port, "add", {"x": "a", "y": "1"})["error"]
