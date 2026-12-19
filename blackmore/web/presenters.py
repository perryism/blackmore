"""
Presenters turn a function's return value into something a runner can show.

A presenter is any callable `presenter(response)`. What it returns decides how WebRunner shows it:

    Html(...)       rendered as HTML (you are responsible for escaping anything untrusted)
    any other str   shown as plain text, as is
    None            the response is shown as plain text, as if there were no presenter
"""
import base64
import html


class Html(str):
    """A str that holds HTML and may be rendered as such. Plain str is always shown as text."""


_MAGIC = [(b"\x89PNG", "image/png"), (b"\xff\xd8", "image/jpeg"), (b"GIF8", "image/gif"), (b"BM", "image/bmp")]


def _mime(raw: bytes) -> str:
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return next((mime for magic, mime in _MAGIC if raw.startswith(magic)), "image/png")


def picture(data) -> Html:
    """
    An <img> for a picture given as base64 text, a data: URI, or the picture's raw bytes.
    The image type is detected from the data.
    """
    if isinstance(data, (bytes, bytearray)):
        src = f"data:{_mime(bytes(data))};base64,{base64.b64encode(data).decode()}"
    else:
        data = "".join(str(data).split())
        if data.startswith("data:"):
            src = data
        else:
            head = data[:24]
            src = f"data:{_mime(base64.b64decode(head + '=' * (-len(head) % 4)))};base64,{data}"
    return Html(f'<p><img src="{html.escape(src)}"></p>')


def text(value) -> Html:
    """A paragraph of text. It is escaped, and its line breaks are kept."""
    return Html(f"<p>{html.escape(str(value))}</p>")


def textarea(value, rows=None) -> Html:
    """
    A read-only textarea: text the user can scroll, select and copy. It is escaped.
    rows defaults to the number of lines in value, between 3 and 20.
    """
    value = str(value)
    rows = rows or min(max(value.count("\n") + 1, 3), 20)
    return Html(f'<textarea readonly rows="{int(rows)}">{html.escape(value)}</textarea>')


_PICTURE_KEYS = ("pictures", "picture")


def default_presenter(response):
    """
    A str is shown as is. A dict with "pictures", "text" and/or "textarea" keys is shown as all
    of its pictures, paragraphs and read-only text boxes, in the order of the dict. Anything
    else is left alone (shown as text).

        {"pictures": ["<base64>", ...], "text": ["foo", "bar"], "textarea": "copy me"}

    Each value may be one item or a list of items.
    """
    if isinstance(response, dict) and any(k in response for k in (*_PICTURE_KEYS, "text", "textarea")):
        parts = []
        for key, value in response.items():
            items = value if isinstance(value, (list, tuple)) else [value]
            if key in _PICTURE_KEYS:
                parts += [picture(item) for item in items]
            elif key in ["text", "texts"]:
                parts += [text(item) for item in items]
            elif key in ["textarea", "textareas"]:
                parts += [textarea(item) for item in items]
        return Html("".join(parts))
    return response
