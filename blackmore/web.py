"""
WebRunner: serve a Blackmore command tree as a small web UI (standard library only).

    web = WebRunner(host="0.0.0.0", port=3311)
    blackmore.execute(runner=web)
"""
import json
import threading
import traceback
from urllib.parse import unquote
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ._functions import _collect, _fields, invoke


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
                    with runner._lock:
                        payload = {"output": invoke(functions[name], values)}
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
