import functools


class DragDropPicture(str):
    """
    A picture, given as a file path.

    It is a plain str: the CLI takes the path as is and your function receives the path.
    Runners are free to do more with it (WebRunner shows a drag and drop zone and a preview).
    """


@functools.lru_cache(maxsize=None)
def _sized(base, rows, cols):
    return type(f"{base.__name__}[{rows}, {cols}]", (base,), {"rows": rows, "cols": cols})


class TextArea(str):
    """
    Free text that may span several lines.

    It is a plain str: the CLI takes it as is and your function receives the text.
    Runners are free to do more with it (WebRunner shows a textarea instead of a one-line input).

    The size is a hint for runners that draw it. Choose it per parameter:

        def foo(a: TextArea, b: TextArea[10], c: TextArea[10, 60]): ...

    TextArea[rows] and TextArea[rows, cols] are str subclasses too. cols=None means full width.
    """

    rows = 6
    cols = None

    def __class_getitem__(cls, size):
        rows, cols = size if isinstance(size, tuple) and len(size) == 2 else (size, None)
        for n in (rows, cols):
            if n is not None and not (isinstance(n, int) and n > 0):
                raise TypeError(f"{cls.__name__}[rows, cols] takes positive integers, got {size!r}")
        return _sized(cls, rows if rows is not None else cls.rows, cols if cols is not None else cls.cols)
