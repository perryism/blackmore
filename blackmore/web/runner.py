"""
WebRunner: serve a Blackmore command tree as a small web UI (standard library only).

    web = WebRunner(host="0.0.0.0", port=3311)
    blackmore.execute(runner=web)
"""
import inspect
import json
import mimetypes
import os
import shutil
import tempfile
import threading
import traceback
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .. import VERSION
from .._functions import _collect, run_captured
from .fields import _fields
from .openai import openai_tools
from .openapi import openapi_spec
from .presenters import Html, default_presenter

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif", ".tif", ".tiff", ".heic"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".mpg", ".mpeg", ".wmv", ".flv", ".3gp"}
MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024
_PAGE = (Path(__file__).with_name("page.html")).read_text(encoding="utf-8")


def _is_image(path):
    return os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS


def _is_media(path):
    """A picture or a video: the only files the web UI accepts and previews."""
    return os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS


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
            "functions": [
                {"name": n, "doc": inspect.getdoc(f) or "", "fields": _fields(f)} for n, f in functions.items()
            ],
        }
        tools, tool_names = openai_tools(functions)
        spec = openapi_spec(blackmore.name, functions, VERSION)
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
                elif url.path == "/api/openai":
                    self._send(200, json.dumps(tools), "application/json")
                elif url.path in ("/api/openapi.json", "/openapi.json"):
                    self._send(200, json.dumps(spec), "application/json")
                elif url.path == "/":
                    self._send(200, _PAGE, "text/html; charset=utf-8")
                elif url.path == "/api/file":
                    self._preview(parse_qs(url.query).get("path", [""])[0])
                else:
                    self._send(404, "not found", "text/plain")

            def _preview(self, path):
                # preview: only picture and video files are ever served, whatever path is asked for
                path = os.path.expanduser(path)
                if not (_is_media(path) and os.path.isfile(path)):
                    return self._send(404, "not found", "text/plain")
                with open(path, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", mimetypes.guess_type(path)[0] or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)

            def _read_body(self, size, out=None):
                while size > 0:  # in chunks: videos are too big to hold in memory
                    chunk = self.rfile.read(min(size, 1024 * 1024))
                    if not chunk:
                        break
                    if out:
                        out.write(chunk)
                    size -= len(chunk)

            def _upload(self, name):
                # a browser never reveals the real path of a dropped file, so the file is
                # copied to a temp folder on the server and that path is what the input shows
                name = os.path.basename(name)
                size = int(self.headers.get("Content-Length", 0))
                kind = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if not _is_media(name) and kind.startswith(("image/", "video/")):
                    # phones often name a file without a real extension: trust its type
                    name += mimetypes.guess_extension(kind) or "." + kind.split("/")[1]
                if not _is_media(name):
                    self._read_body(size)  # a reply sent while the browser is still uploading is lost
                    return self._json(400, {"error": "not a picture or video"})
                if size > MAX_UPLOAD_BYTES:
                    return self._json(413, {"error": "file too large"})
                if runner._uploads is None:
                    runner._uploads = tempfile.mkdtemp(prefix="blackmore-")
                folder = tempfile.mkdtemp(dir=runner._uploads)  # keeps the original file name
                path = os.path.join(folder, name)
                with open(path, "wb") as f:
                    self._read_body(size, f)
                self._json(200, {"path": path})

            def do_POST(self):
                url = urlparse(self.path)
                if url.path == "/api/upload":
                    try:
                        return self._upload(parse_qs(url.query).get("name", [""])[0])
                    except Exception as e:  # say what went wrong instead of dropping the connection
                        traceback.print_exc()
                        return self._json(500, {"error": f"server could not save the file: {e}"})
                prefix = "/api/run/"
                name = url.path[len(prefix):] if url.path.startswith(prefix) else None
                name = name and unquote(name)
                name = tool_names.get(name, name)  # the OpenAI tool name works too
                if name not in functions:
                    return self._send(404, json.dumps({"error": "unknown function"}), "application/json")
                try:
                    values = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                    with runner._lock:
                        text, result = run_captured(functions[name], values)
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
