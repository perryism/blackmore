class DragDropPicture(str):
    """
    A picture, given as a file path.

    It is a plain str: the CLI takes the path as is and your function receives the path.
    Runners are free to do more with it (WebRunner shows a drag and drop zone and a preview).
    """
