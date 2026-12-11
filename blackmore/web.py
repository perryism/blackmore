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
import mimetypes
import os
import shutil
import tempfile
import threading
import typing
import traceback
from urllib.parse import parse_qs, unquote, urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .inputs import DragDropPicture, TextArea
from .presenters import Html, default_presenter

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif", ".tif", ".tiff", ".heic"}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


def _is_image(path):
    return os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS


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
        elif isinstance(base, type) and issubclass(base, DragDropPicture):
            field["type"] = "picture"
        elif isinstance(base, type) and issubclass(base, TextArea):
            field["type"], field["rows"], field["cols"] = "textarea", base.rows, base.cols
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


class WebRunner:
    def __init__(self, host: str = "127.0.0.1", port=8000, presenter=None):
        """
        presenter: optional callable(response) that decides how a function's return value is shown.
        Return Html(...) to render HTML, any other str for plain text, or None to show the
        response as plain text. Defaults to default_presenter (pictures and text in a dict).
        """
        self.host = host
        self.port = int(port)
        self.presenter = presenter or default_presenter
        self._lock = threading.Lock()  # stdout capture is process wide, run one call at a time
        self._uploads = None  # temp folder for dropped pictures, created on first drop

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

            def _json(self, status, payload):
                self._send(status, json.dumps(payload), "application/json")

            def do_GET(self):
                url = urlparse(self.path)
                if url.path == "/api/functions":
                    self._send(200, json.dumps(schema), "application/json")
                elif url.path == "/":
                    self._send(200, _PAGE, "text/html; charset=utf-8")
                elif url.path == "/api/file":
                    self._preview(parse_qs(url.query).get("path", [""])[0])
                else:
                    self._send(404, "not found", "text/plain")

            def _preview(self, path):
                # picture preview: only image files are ever served, whatever path is asked for
                path = os.path.expanduser(path)
                if not (_is_image(path) and os.path.isfile(path)):
                    return self._send(404, "not found", "text/plain")
                with open(path, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", mimetypes.guess_type(path)[0] or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)

            def _upload(self, name):
                # a browser never reveals the real path of a dropped file, so the picture is
                # copied to a temp folder on the server and that path is what the input shows
                name = os.path.basename(name)
                size = int(self.headers.get("Content-Length", 0))
                if not _is_image(name):
                    return self._json(400, {"error": "not a picture"})
                if size > MAX_UPLOAD_BYTES:
                    return self._json(413, {"error": "picture too large"})
                if runner._uploads is None:
                    runner._uploads = tempfile.mkdtemp(prefix="blackmore-")
                folder = tempfile.mkdtemp(dir=runner._uploads)  # keeps the original file name
                path = os.path.join(folder, name)
                with open(path, "wb") as f:
                    f.write(self.rfile.read(size))
                self._json(200, {"path": path})

            def do_POST(self):
                url = urlparse(self.path)
                if url.path == "/api/upload":
                    return self._upload(parse_qs(url.query).get("name", [""])[0])
                prefix = "/api/run/"
                name = url.path[len(prefix):] if url.path.startswith(prefix) else None
                name = name and unquote(name)
                if name not in functions:
                    return self._send(404, json.dumps({"error": "unknown function"}), "application/json")
                try:
                    values = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                    out = io.StringIO()
                    with runner._lock, contextlib.redirect_stdout(out):
                        result = _call(functions[name], values)
                    text = out.getvalue()
                    payload = {"output": text}
                    if result is not None:
                        shown = runner.presenter(result)
                        if isinstance(shown, Html):
                            payload["html"] = str(shown)
                        else:
                            payload["output"] += f"{result if shown is None else shown}\n"
                except Exception as e:
                    payload = {"error": "".join(traceback.format_exception_only(type(e), e)).strip()}
                self._send(200, json.dumps(payload), "application/json")

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer((self.host, self.port), Handler)
        print(f"{blackmore.name} listening on http://{self.host}:{self.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
            if self._uploads:
                shutil.rmtree(self._uploads, ignore_errors=True)
                self._uploads = None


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
  label input[type=checkbox] { margin: 0 .5rem 0 0; }
  input[type=text], input[type=number], select, textarea { width: 100%; padding: .4rem; font: inherit; box-sizing: border-box; }
  textarea { display: block; resize: vertical; }
  textarea[cols] { width: auto; max-width: 100%; }
  .go { margin-top: 1rem; padding: .5rem 1.2rem; font: inherit; cursor: pointer; }
  .drop { border: 2px dashed #9ca3af; border-radius: 6px; padding: .6rem; background: #fafafa; }
  .drop:has(input:disabled) { opacity: .5; }
  .drop.over { border-color: #2563eb; background: #eff6ff; }
  .hint { margin-top: .4rem; font-size: .85rem; color: #6b7280; text-align: center; }
  .preview { display: block; max-width: 100%; max-height: 260px; margin-top: .5rem; border-radius: 4px; }
  .preview[hidden] { display: none; }
  pre { background: #f4f4f5; padding: .8rem; min-height: 2.5rem; white-space: pre-wrap; }
  #rich img { max-width: 100%; }
  #rich p { white-space: pre-wrap; }
  pre.err { background: #fee2e2; color: #991b1b; }
</style>
<h1 id="title"></h1>
<nav id="tabs"></nav>
<form id="form"></form>
<pre id="out"></pre>
<div id="rich"></div>
<script>
let fns = [], current = null, appTitle = "";
const $ = id => document.getElementById(id);

function el(tag, props, ...kids) {
  const e = Object.assign(document.createElement(tag), props);
  kids.forEach(k => e.append(k));
  return e;
}

// A picture field: a text input holding the path, a preview, and a drop zone.
// A dropped file is uploaded and the server-side path it was saved under goes in the input.
function pictureControl(f) {
  const input = el("input", {type: "text", required: true, placeholder: "/path/to/picture.jpg, or drop a picture here"});
  const img = el("img", {className: "preview", hidden: true});
  const hint = el("div", {className: "hint", textContent: "Drop a picture here"});
  const zone = el("div", {className: "drop"}, input, img, hint);
  input.refresh = () => {
    img.hidden = true;
    if (input.value) img.src = "/api/file?path=" + encodeURIComponent(input.value);
  };
  img.onload = () => img.hidden = false;
  img.onerror = () => img.hidden = true;
  input.addEventListener("change", input.refresh);

  zone.addEventListener("dragover", e => { e.preventDefault(); if (!input.disabled) zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", async e => {
    e.preventDefault();
    zone.classList.remove("over");
    if (input.disabled) return;
    const file = e.dataTransfer.files[0];
    if (file) {
      const res = await fetch("/api/upload?name=" + encodeURIComponent(file.name), {method: "POST", body: file});
      const data = await res.json();
      if (data.error) return alert(data.error);
      input.value = data.path;
    } else {
      input.value = e.dataTransfer.getData("text/plain").trim(); // e.g. a path dragged from a terminal
    }
    input.refresh();
    input.dispatchEvent(new Event("input", {bubbles: true})); // so the value is saved
  });
  return {input, node: zone};
}

function control(f) {
  if (f.type === "picture") return pictureControl(f);
  if (f.type === "textarea") {
    const input = el("textarea", {required: true, rows: f.rows});
    if (f.cols) input.cols = f.cols;  // fixed width (never wider than the page); otherwise full width
    if (f.default !== undefined && f.default !== null) input.value = f.default;
    return {input, node: input};
  }
  let input;
  if (f.type === "enum" || f.type === "bool") {
    const choices = f.type === "bool" ? ["True", "False"] : f.choices;
    input = el("select", {}, ...choices.map(c => el("option", {value: c, textContent: c})));
    if (f.default !== undefined) input.value = f.type === "bool" ? (f.default ? "True" : "False") : f.default;
  } else {
    const isNum = f.type === "int" || f.type === "float";
    input = el("input", {type: isNum ? "number" : "text", required: true});
    if (f.type === "int") input.step = "1"; else if (f.type === "float") input.step = "any";
    if (f.default !== undefined && f.default !== null) input.value = f.default;
  }
  return {input, node: input};
}

// Remember what was typed, per function, in the browser (localStorage is per origin, i.e. host:port).
const storeKey = fn => "blackmore:" + appTitle + ":" + fn.name;

function save() {
  const state = {};
  current.fields.forEach(f => {
    const {input, box} = current.controls[f.name];
    state[f.name] = {value: input.value, on: box ? box.checked : true};
  });
  try { localStorage.setItem(storeKey(current), JSON.stringify(state)); } catch (e) {}
}

function restore(fn) {
  let state;
  try { state = JSON.parse(localStorage.getItem(storeKey(fn))) || {}; } catch (e) { return; }
  fn.fields.forEach(f => {
    const saved = state[f.name], {input, box} = fn.controls[f.name];
    if (!saved) return;
    // a select only takes a value it still offers (the function's enum may have changed)
    if (input.tagName !== "SELECT" || [...input.options].some(o => o.value === saved.value)) input.value = saved.value;
    if (box) { box.checked = saved.on; input.disabled = !saved.on; }
    if (input.refresh) input.refresh();
  });
}

function show(fn) {
  current = fn;
  $("out").textContent = ""; $("out").className = ""; $("out").hidden = false; $("rich").innerHTML = "";
  [...$("tabs").children].forEach(b => b.classList.toggle("active", b.textContent === fn.name));
  const form = $("form");
  form.replaceChildren();
  fn.controls = {};
  fn.fields.forEach(f => {
    const {input, node} = control(f);
    const label = el("label", {});
    let box = null;
    if (!f.required) {
      // optional: unchecked means "leave it out" (the function's default / None is used)
      box = el("input", {type: "checkbox", title: "include this value", onchange: () => input.disabled = !box.checked});
      input.disabled = true;
      label.append(box);
    }
    label.append(f.name);
    fn.controls[f.name] = {input, box};
    form.append(label, node);
  });
  form.append(el("button", {type: "submit", className: "go", textContent: "Submit"}));
  restore(fn);
}

// a picture dropped outside a drop zone would make the browser navigate away from the form
["dragover", "drop"].forEach(t => window.addEventListener(t, e => e.preventDefault()));

$("form").addEventListener("input", () => save());
$("form").addEventListener("change", () => save());

$("form").addEventListener("submit", async e => {
  e.preventDefault();
  const values = {};
  current.fields.forEach(f => {
    const {input, box} = current.controls[f.name];
    if (box && !box.checked) return;
    values[f.name] = f.type === "bool" ? input.value === "True" : input.value;
  });
  const res = await fetch("/api/run/" + encodeURIComponent(current.name), {method: "POST", body: JSON.stringify(values)});
  const data = await res.json();
  $("out").className = data.error ? "err" : "";
  $("out").textContent = data.error || data.output;
  $("rich").innerHTML = data.html || "";  // from the presenter, which is trusted code
  $("out").hidden = !!data.html && !data.output && !data.error;
});

fetch("/api/functions").then(r => r.json()).then(s => {
  fns = s.functions;
  $("title").textContent = document.title = appTitle = s.title;
  fns.forEach(fn => $("tabs").append(el("button", {type: "button", textContent: fn.name, onclick: () => show(fn)})));
  if (fns.length) show(fns[0]);
});
</script>
"""
