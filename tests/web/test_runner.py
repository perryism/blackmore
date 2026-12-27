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
    """Add two numbers"""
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
    assert [f["doc"] for f in schema["functions"]] == ["Add two numbers", ""]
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
    # videos are accepted and previewed too
    up = urllib.request.Request(f"{base}/api/upload?name=clip.mp4", b"video")
    clip = json.load(urllib.request.urlopen(up))["path"]
    assert os.path.basename(clip) == "clip.mp4" and open(clip, "rb").read() == b"video"
    res = urllib.request.urlopen(f"{base}/api/file?path={clip}")
    assert res.headers["Content-Type"] == "video/mp4" and res.read() == b"video"
    # a phone may send a name without an extension: the type decides
    up = urllib.request.Request(f"{base}/api/upload?name=1000012345", PNG, headers={"Content-Type": "image/png"})
    assert json.load(urllib.request.urlopen(up))["path"].endswith(".png")
    # a rejected upload still gets its answer, even when the body is big
    big = urllib.request.Request(f"{base}/api/upload?name=evil.sh", b"x" * 5_000_000)
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(big)
    assert e.value.code == 400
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


# --- presenters ---------------------------------------------------------------

import base64

from blackmore import Html, default_presenter
from blackmore.web.presenters import picture, text, textarea

PNG_B64 = base64.b64encode(PNG).decode()


def rotate(x: int):
    return {"pictures": [PNG_B64, PNG_B64], "text": ["foo <b>", "bar\nbaz"]}


def plain(x: int):
    return "just text"


def numbers(x: int):
    return [1, 2, 3]


def test_default_presenter():
    assert default_presenter("hi") == "hi" and not isinstance(default_presenter("hi"), Html)
    assert default_presenter([1, 2]) == [1, 2]
    assert default_presenter({"other": 1}) == {"other": 1}
    html = default_presenter({"pictures": [PNG_B64], "text": "a<b"})
    assert isinstance(html, Html)
    assert html == f'<p><img src="data:image/png;base64,{PNG_B64}"></p><p>a&lt;b</p>'
    # order follows the dict, a single value works like a list, "picture" is accepted too
    assert default_presenter({"text": ["x"], "picture": PNG_B64}).startswith("<p>x</p><p><img")


def test_picture_formats():
    assert picture(PNG).startswith('<p><img src="data:image/png;base64,')
    assert 'src="data:image/jpeg;base64,' in picture(base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 20).decode())
    assert 'src="data:image/gif;base64,' in picture("data:image/gif;base64,R0lGOD")
    assert text("a\n<b>") == "<p>a\n&lt;b&gt;</p>"


def test_textarea_presenter():
    assert textarea("a\n<b>") == '<textarea readonly rows="3">a\n&lt;b&gt;</textarea>'
    assert 'rows="20"' in textarea("x\n" * 50) and 'rows="7"' in textarea("x", rows=7)
    html = default_presenter({"text": "intro", "textarea": ["one", "two"]})
    assert html == "<p>intro</p>" + textarea("one") + textarea("two")
    assert default_presenter({"textarea": "only"}) == textarea("only")  # the key alone is enough


def test_web_presenter():
    port = 3396
    app = Blackmore("R", [rotate, plain, numbers])
    threading.Thread(target=app.execute, kwargs={"runner": WebRunner(port=port)}, daemon=True).start()
    time.sleep(0.3)

    rich = _post(port, "rotate", {"x": "1"})
    assert rich["output"] == "" and rich["html"].count("<img") == 2 and "foo &lt;b&gt;" in rich["html"]
    assert _post(port, "plain", {"x": "1"}) == {"output": "just text\n"}
    assert _post(port, "numbers", {"x": "1"}) == {"output": "[1, 2, 3]\n"}


def test_custom_presenter():
    port = 3395

    def presenter(response):
        if isinstance(response, str):
            return response.upper()  # a plain str is plain text
        if isinstance(response, dict):
            return Html("<i>dict</i>")
        return None  # not handled: shown as text

    app = Blackmore("C", [plain, rotate, numbers])
    threading.Thread(target=app.execute, kwargs={"runner": WebRunner(port=port, presenter=presenter)}, daemon=True).start()
    time.sleep(0.3)
    assert _post(port, "plain", {"x": "1"}) == {"output": "JUST TEXT\n"}
    assert _post(port, "rotate", {"x": "1"}) == {"output": "", "html": "<i>dict</i>"}
    assert _post(port, "numbers", {"x": "1"}) == {"output": "[1, 2, 3]\n"}


# --- Enum parameters are dropdowns --------------------------------------------

import enum
import sys
from typing import Optional

from blackmore.web.fields import _fields


class Color(enum.Enum):
    RED = "r"
    BLUE = "b"


class Mode(str, enum.Enum):
    FAST = "fast"


def pick(a: Color, b: Mode, c: Optional[Color], d: Color = Color.BLUE):
    return a


def test_enum_params_are_dropdowns():
    kinds = {f["name"]: (f["type"], f.get("choices"), f["required"]) for f in _fields(pick)}
    assert kinds["a"] == ("enum", ["RED", "BLUE"], True)
    assert kinds["b"] == ("enum", ["FAST"], True)  # a str mixin does not turn it into a text box
    assert kinds["c"] == ("enum", ["RED", "BLUE"], False)
    assert kinds["d"] == ("enum", ["RED", "BLUE"], False)


@pytest.mark.skipif(sys.version_info < (3, 10), reason="X | None needs Python 3.10")
def test_enum_with_pipe_none_is_a_dropdown():
    ns = {"Color": Color}
    exec("def f(a: Color | None = None, n: int | None = None): ...", ns)
    fields = {f["name"]: f for f in _fields(ns["f"])}
    assert fields["a"]["type"] == "enum" and fields["a"]["choices"] == ["RED", "BLUE"]
    assert fields["n"]["type"] == "int"


# --- OpenAI function-calling spec ---------------------------------------------

def test_openai_tools():
    port = 3394
    app = Blackmore("O", [add, pick, Blackmore("Math", [calc])])
    threading.Thread(target=app.execute, kwargs={"runner": WebRunner(port=port)}, daemon=True).start()
    time.sleep(0.3)

    tools = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/openai"))
    assert [t["type"] for t in tools] == ["function"] * 3
    by_name = {t["function"]["name"]: t["function"] for t in tools}
    assert list(by_name) == ["add", "pick", "math_calc"]  # "math calc" is not a legal OpenAI name

    assert by_name["add"]["description"] == "Add two numbers"
    assert by_name["add"]["parameters"] == {
        "type": "object",
        "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}},
        "required": ["x", "y"],
    }

    props = by_name["pick"]["parameters"]["properties"]
    assert props["a"] == {"type": "string", "enum": ["RED", "BLUE"]}
    assert props["d"] == {"type": "string", "enum": ["RED", "BLUE"], "default": "BLUE"}
    assert by_name["pick"]["parameters"]["required"] == ["a", "b"]  # c is Optional, d has a default

    # a tool call can be run under the name it was given
    assert _post(port, "math_calc", {"op": "SUB", "x": "10", "y": "4"}) == {"output": "6\n"}


# --- OpenAPI spec -------------------------------------------------------------

def test_openapi_spec():
    port = 3393
    app = Blackmore("O", [add, pick, Blackmore("Math", [calc])])
    threading.Thread(target=app.execute, kwargs={"runner": WebRunner(port=port)}, daemon=True).start()
    time.sleep(0.3)

    spec = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/openapi.json"))
    assert spec["openapi"].startswith("3.")
    assert spec["info"]["title"] == "O"
    assert list(spec["paths"]) == ["/api/run/add", "/api/run/pick", "/api/run/math_calc"]

    op = spec["paths"]["/api/run/add"]["post"]
    assert op["summary"] == "Add two numbers"
    assert op["requestBody"]["content"]["application/json"]["schema"] == {
        "type": "object",
        "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}},
        "required": ["x", "y"],
    }
    pick_schema = spec["paths"]["/api/run/pick"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert pick_schema["properties"]["a"] == {"type": "string", "enum": ["RED", "BLUE"]}
    assert pick_schema["required"] == ["a", "b"]
