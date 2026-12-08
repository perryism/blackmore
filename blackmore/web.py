"""
WebRunner: serve a Blackmore command tree as a small web UI (standard library only).

    web = WebRunner(host="0.0.0.0", port=3311)
    blackmore.execute(runner=web)
"""
import asyncio
import contextlib
import enum
import inspect
import io
import json
import threading
import typing
import traceback
from urllib.parse import unquote
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _unwrap(annotation):
    """Return (base type, optional?, callable-metadata-or-None) for an annotation."""
    injected = None
    if hasattr(annotation, "__metadata__"):
        meta = annotation.__metadata__[0]
        injected = meta if callable(meta) else None
        annotation = annotation.__origin__
    optional = False
    if typing.get_origin(annotation) is typing.Union:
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
        if base is bool:
            kwargs[name] = bool(raw)
        elif raw is None or raw == "":
            if p.default is not inspect.Parameter.empty:
                continue
            if optional:
                kwargs[name] = None
            else:
                raise ValueError(f"{name} is required")
        elif isinstance(base, type) and issubclass(base, enum.Enum):
            kwargs[name] = base[raw]
        elif base in (int, float):
            kwargs[name] = base(raw)
        else:
            kwargs[name] = raw

    if inspect.iscoroutinefunction(function):
        return asyncio.run(function(**kwargs))
    return function(**kwargs)


class WebRunner:
    def __init__(self, host: str = "127.0.0.1", port=8000):
        self.host = host
        self.port = int(port)
        self._lock = threading.Lock()  # stdout capture is process wide, run one call at a time

    def run(self, blackmore):
        functions = _collect(blackmore)
        schema = {
            "title": blackmore.name,
            "functions": [{"name": n, "fields": _fields(f)} for n, f in functions.items()],
        }
        runner = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, status, body, content_type):
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == "/api/functions":
                    self._send(200, json.dumps(schema), "application/json")
                elif self.path == "/":
                    self._send(200, _PAGE, "text/html; charset=utf-8")
                else:
                    self._send(404, "not found", "text/plain")

            def do_POST(self):
                prefix = "/api/run/"
                name = self.path[len(prefix):] if self.path.startswith(prefix) else None
                name = name and unquote(name)
                if name not in functions:
                    return self._send(404, json.dumps({"error": "unknown function"}), "application/json")
                try:
                    values = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                    out = io.StringIO()
                    with runner._lock, contextlib.redirect_stdout(out):
                        result = _call(functions[name], values)
                    text = out.getvalue()
                    if result is not None:
                        text += f"{result}\n"
                    payload = {"output": text}
                except Exception as e:
                    payload = {"error": "".join(traceback.format_exception_only(type(e), e)).strip()}
                self._send(200, json.dumps(payload), "application/json")

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer((self.host, self.port), Handler)
        print(f"{blackmore.name} listening on http://{self.host}:{self.port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


_PAGE = """<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Blackmore</title>
<style>
  body { font: 15px system-ui, sans-serif; max-width: 640px; margin: 2rem auto; padding: 0 1rem; color: #222; }
  h1 { font-size: 1.3rem; }
  nav { display: flex; flex-wrap: wrap; gap: .25rem; border-bottom: 1px solid #ccc; }
  nav button { border: 0; background: none; padding: .5rem .9rem; cursor: pointer; font: inherit; border-bottom: 2px solid transparent; }
  nav button.active { border-bottom-color: #2563eb; color: #2563eb; font-weight: 600; }
  label { display: block; margin: .8rem 0 .2rem; font-weight: 600; }
  input[type=text], input[type=number], select { width: 100%; padding: .4rem; font: inherit; box-sizing: border-box; }
  .go { margin-top: 1rem; padding: .5rem 1.2rem; font: inherit; cursor: pointer; }
  pre { background: #f4f4f5; padding: .8rem; min-height: 2.5rem; white-space: pre-wrap; }
  pre.err { background: #fee2e2; color: #991b1b; }
</style>
<h1 id="title"></h1>
<nav id="tabs"></nav>
<form id="form"></form>
<pre id="out"></pre>
<script>
let fns = [], current = null;
const $ = id => document.getElementById(id);

function el(tag, props, ...kids) {
  const e = Object.assign(document.createElement(tag), props);
  kids.forEach(k => e.append(k));
  return e;
}

function show(fn) {
  current = fn;
  $("out").textContent = ""; $("out").className = "";
  [...$("tabs").children].forEach(b => b.classList.toggle("active", b.textContent === fn.name));
  const form = $("form");
  form.replaceChildren();
  fn.fields.forEach(f => {
    let input;
    if (f.type === "enum") {
      input = el("select", {name: f.name}, ...f.choices.map(c => el("option", {value: c, textContent: c})));
    } else if (f.type === "bool") {
      input = el("input", {type: "checkbox", name: f.name, checked: !!f.default});
    } else {
      const isNum = f.type === "int" || f.type === "float";
      input = el("input", {type: isNum ? "number" : "text", name: f.name, required: f.required});
      if (f.type === "int") input.step = "1"; else if (f.type === "float") input.step = "any";
    }
    if (f.default !== undefined && f.type !== "bool") input.value = f.default;
    form.append(el("label", {textContent: f.name + (f.required ? "" : " (optional)")}), input);
  });
  form.append(el("button", {type: "submit", className: "go", textContent: "Submit"}));
}

$("form").addEventListener("submit", async e => {
  e.preventDefault();
  const values = {};
  current.fields.forEach(f => {
    const i = $("form").elements[f.name];
    values[f.name] = f.type === "bool" ? i.checked : i.value;
  });
  const res = await fetch("/api/run/" + encodeURIComponent(current.name), {method: "POST", body: JSON.stringify(values)});
  const data = await res.json();
  $("out").className = data.error ? "err" : "";
  $("out").textContent = data.error || data.output;
});

fetch("/api/functions").then(r => r.json()).then(s => {
  fns = s.functions;
  $("title").textContent = document.title = s.title;
  fns.forEach(fn => $("tabs").append(el("button", {type: "button", textContent: fn.name, onclick: () => show(fn)})));
  if (fns.length) show(fns[0]);
});
</script>
"""
