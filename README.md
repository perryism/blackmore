# Overview
Blackmore is a Python library that allows developers to create command-line tools more efficiently by automatically converting Python functions into CLI commands. It uses Python type annotations to generate argument parsers and command structures.

## Key Features
* Function-to-CLI Conversion: Takes regular Python functions with type annotations and automatically creates command-line interfaces for them
i* Type Safety: Requires functions to have proper type annotations and validates them
* Nested Commands: Supports hierarchical command structures with subcommands
* Standard Input Support: Can handle stdin input through special annotations
* Complex Type Support: Handles enums, optional parameters, and custom type parsers
* Async Support: Can execute async functions

## Examples

<pre>
def add(x: int, y: int):
    print(x + y)

from enum import Enum

class Algorithm(Enum):
    ADD = "ADD"
    SUBTRACT = "SUBTRACT"

def calculate(algorithm: Algorithm, x: int, y: int):
    if algorithm == Algorithm.ADD:
        print(add(x, y))
    elif algorithm == Algorithm.SUBTRACT:
        print(x - y)
    else:
        print("not support")

blackmore = Blackmore("Perry", [add, calculate])
blackmore.execute()
</pre>

<pre>
blackmore add 3 26
</pre>

# Standard Input

<pre>
from typing import Annotated
import tomllib

def to_json(x: Annotated[str, lambda: sys.stdin.read()]):
    print(tomllib.loads(x))

blackmore = Blackmore("Perry", [to_json])
blackmore.execute()
</pre>

<pre>
cat pyproject.toml | blackmore to_json
</pre>

# Complex type

<pre>

from blackmore import parser
from datetime import date, timedelta
from typing import Annotated, Optional

@parser(date_str=lambda s: date.fromisoformat(s))
def to_datetime(date_obj: Annotated[date, "%Y-%m-%d"], plusdays: Optional[int]):
    print(date_obj + timedelta(days=plusdays or 0))
    assert type(date_obj) == date

blackmore = Blackmore("Perry", [to_datetime])
blackmore.execute()
</pre>

<pre>
python test.py to_datetime '2022-11-11'
</pre>

## Decorator

Commands can also be registered with the Blackmore object as a decorator:

<pre>
blackmore = Blackmore("math")

@blackmore
def add(x: int, y: int) -> int:
    print(x + y)

@blackmore
def subtract(x: int, y: int) -> int:
    print(x - y)

blackmore.execute()
</pre>

## Nested commands

<pre>

def ls(path: str):
    print(os.listdir(path))

def cat(file_name: str):
    with open(file_name) as f:
        print(f.read())

math = Blackmore("Math", [add, calculate])
utils = Blackmore("Utils", [ls, cat])

blackmore = Blackmore("Perry", [math, utils])

blackmore.execute()

</pre>

## Web UI

Pass a `WebRunner` to `execute` to serve the same functions as a web page (one tab per function, a form per tab). No extra dependencies.

<pre>
from blackmore import Blackmore, WebRunner

blackmore = Blackmore("Perry", [add, calculate])
blackmore.execute(runner=WebRunner(host="0.0.0.0", port=3311))
</pre>

Then open http://localhost:3311. Nested `Blackmore` objects show up as tabs named `math add`. The page can run your functions, so bind to `127.0.0.1` (the default) unless you want it reachable from the network.

### Dropdowns

A parameter annotated with an `Enum` becomes a dropdown with one option per member. The option is the member's name, and your function receives the `Enum` member, as it does on the command line.

<pre>
from enum import Enum
from blackmore import Blackmore, WebRunner

class Algorithm(Enum):
    ADD = "ADD"
    SUBTRACT = "SUBTRACT"

def add(x: int, y: int):
    print(x + y)

def calculate(algorithm: Algorithm, x: int, y: int):
    if algorithm == Algorithm.ADD:
        print(add(x, y))
    elif algorithm == Algorithm.SUBTRACT:
        print(x - y)
    else:
        print("not support")

blackmore = Blackmore("Perry", [add, calculate])
blackmore.execute(runner=WebRunner(port=3311))
</pre>

The `algorithm` field on the `calculate` tab is:

<pre>
&lt;select&gt;
  &lt;option value="ADD"&gt;ADD&lt;/option&gt;
  &lt;option value="SUBTRACT"&gt;SUBTRACT&lt;/option&gt;
&lt;/select&gt;
</pre>

`bool` parameters are a True/False dropdown too. Parameters with a default value, or typed `Optional[...]`, get a checkbox in front of them: unticked means "leave it out", so your function's own default (or `None`) is used.

### Pictures

Annotate a parameter with `DragDropPicture` to take a picture by path. It is a `str` subclass, so on the command line it is just a path, and your function receives the path.

<pre>
from blackmore import Blackmore, DragDropPicture

def dimension(pic: DragDropPicture):
    ...
</pre>

In the web UI the field shows a preview and accepts a drop of a picture or a video (or a click to choose one from your computer) (the name is historical). Browsers never reveal the real location of a dropped file, so a dropped picture is uploaded to a temporary folder on the server (removed when it stops) and the input shows that path. Typing or pasting a path that exists on the server previews it too.

### Multi-line text

`TextArea` is another `str` subclass: a plain string on the command line, and a textarea in the web UI.

<pre>
from blackmore import TextArea

def summarize(text: TextArea):
    ...
</pre>

Pick the size per parameter with `TextArea[rows]` or `TextArea[rows, cols]` (default is 6 rows, full width). These are `str` subclasses too, so the command line is unaffected.

<pre>
def summarize(short: TextArea[3], long: TextArea[20, 80]):
    ...
</pre>

### Presenting results in the web UI

By default a returned string is shown as text. A dict with `pictures` (base64 images, data URIs or raw bytes), `text` and/or `textarea` keys is shown as all its pictures, paragraphs and read-only text boxes (good for output people want to copy), in the order of the dict.

<pre>
def rotate(pic: DragDropPicture):
    return {"pictures": [base64_png], "text": ["foo", "bar"], "textarea": log_output}
</pre>

Pass a `presenter` to decide yourself. It gets the returned value and returns `Html(...)` to render HTML, any other `str` to show plain text, or `None` to show the value as text. You are responsible for escaping anything untrusted inside `Html`; `blackmore.web.presenters.text()` and `picture()` build escaped fragments.

<pre>
from blackmore import Html, WebRunner, default_presenter

def presenter(response):
    if isinstance(response, Report):
        return Html(f"&lt;h2&gt;{escape(response.title)}&lt;/h2&gt;")
    return default_presenter(response)

blackmore.execute(runner=WebRunner(port=3311, presenter=presenter))
</pre>

### OpenAI tools

The web runner also describes every function as an [OpenAI function-calling](https://platform.openai.com/docs/guides/function-calling) tool at `GET /api/openai`. The response is a list you can pass straight to `tools=`.

<pre>
curl http://localhost:3311/api/openai
</pre>

Parameter types map to JSON schema (`int` to `integer`, `float` to `number`, `bool` to `boolean`, an `Enum` to a string `enum` of the member names, everything else to `string`). Parameters that are `Optional` or have a default are left out of `required`. Names may only contain letters, digits, `_` and `-`, so a nested command `math add` is named `math_add`. To run a tool call, POST its arguments to `/api/run/math_add`.

### OpenAPI (Swagger)

The web runner also publishes an [OpenAPI 3](https://spec.openapis.org/oas/v3.0.3) document for every function at `GET /api/openapi.json`. Each function is a `POST /api/run/{name}` operation taking its arguments as a JSON body, with the same type mapping and `required` rules as the OpenAI tools. Load the URL into Swagger UI, Postman or a client generator.

<pre>
curl http://localhost:3311/api/openapi.json
</pre>
