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


_PICTURE_KEYS = ("pictures", "picture")


def default_presenter(response):
    """
    A str is shown as is. A dict with "pictures" and/or "text" keys is shown as all of its
    pictures and texts, in the order of the dict. Anything else is left alone (shown as text).

        {"pictures": ["<base64>", ...], "text": ["foo", "bar"]}

    Each value may be one item or a list of items.
    """
    if isinstance(response, dict) and any(k in response for k in (*_PICTURE_KEYS, "text")):
        parts = []
        for key, value in response.items():
            items = value if isinstance(value, (list, tuple)) else [value]
            if key in _PICTURE_KEYS:
                parts += [picture(item) for item in items]
            elif key == "text":
                parts += [text(item) for item in items]
        return Html("".join(parts))
    return response
