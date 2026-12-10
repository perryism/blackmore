import json
import threading
import time
import urllib.request
from enum import Enum

import pytest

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


# --- DragDropPicture ----------------------------------------------------------

import os
import urllib.error

from blackmore import DragDropPicture

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360000002000001e221bc330000000049454e44ae426082"
)


def describe(pic: DragDropPicture):
    return f"{type(pic).__name__}:{pic}"


def test_picture_field_preview_and_upload(tmp_path):
    port = 3398
    app = Blackmore("P", [describe])
    threading.Thread(target=app.execute, kwargs={"runner": WebRunner(port=port)}, daemon=True).start()
    time.sleep(0.3)
    base = f"http://127.0.0.1:{port}"

    schema = json.load(urllib.request.urlopen(f"{base}/api/functions"))
    assert schema["functions"][0]["fields"][0]["type"] == "picture"

    # the function receives the path, typed as DragDropPicture
    assert _post(port, "describe", {"pic": "/Users/Pictures/cat.jpg"}) == {"output": "DragDropPicture:/Users/Pictures/cat.jpg\n"}

    # preview serves a picture by path ...
    cat = tmp_path / "cat.png"
    cat.write_bytes(PNG)
    res = urllib.request.urlopen(f"{base}/api/file?path={cat}")
    assert res.headers["Content-Type"] == "image/png" and res.read() == PNG

    # ... but nothing that is not a picture, and nothing that does not exist
    secret = tmp_path / "secret.txt"
    secret.write_text("hi")
    for path in (secret, tmp_path / "missing.png"):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"{base}/api/file?path={path}")
        assert e.value.code == 404

    # a dropped picture is saved on the server under its own file name
    up = urllib.request.Request(f"{base}/api/upload?name=../../dog.png", PNG)
    saved = json.load(urllib.request.urlopen(up))["path"]
    assert os.path.basename(saved) == "dog.png" and open(saved, "rb").read() == PNG
    bad = urllib.request.Request(f"{base}/api/upload?name=evil.sh", b"x")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(bad)
    assert e.value.code == 400


# --- TextArea -----------------------------------------------------------------

from blackmore import TextArea


def sizes(a: TextArea, b: TextArea[10], c: TextArea[10, 60]):
    return f"{type(a).__name__}|{type(b).__name__}|{type(c).__name__}"


def shout(text: TextArea):
    return f"{type(text).__name__}:{text.upper()}"


def test_text_area_field():
    port = 3397
    app = Blackmore("T", [shout, sizes])
    threading.Thread(target=app.execute, kwargs={"runner": WebRunner(port=port)}, daemon=True).start()
    time.sleep(0.3)
    schema = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/functions"))
    assert schema["functions"][0]["fields"][0]["type"] == "textarea"
    assert [(f["rows"], f["cols"]) for f in schema["functions"][1]["fields"]] == [(6, None), (10, None), (10, 60)]
    assert _post(port, "shout", {"text": "line one\nline two"}) == {"output": "TextArea:LINE ONE\nLINE TWO\n"}
