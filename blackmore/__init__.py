VERSION="0.8.0"

from .blackmore import Blackmore
from .blackmore import parser
from .mcp import McpRunner

# The web UI lives in blackmore.web. These names stay importable from the top level, but the
# web package is only loaded when one of them is used, so the CLI never pays for it.
_WEB_NAMES = ("WebRunner", "DragDropPicture", "TextArea", "Html", "default_presenter")


def __getattr__(name):
    if name in _WEB_NAMES:
        from . import web
        return getattr(web, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

