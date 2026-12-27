import argparse
from enum import Enum, EnumMeta
import typing
import inspect
import asyncio
from typing import Union
import os

def _str_to_bool(value: str) -> bool:
    """
    Parse a command line boolean: True, true, False or false.
    """
    if value in ("True", "true"):
        return True
    if value in ("False", "false"):
        return False
    raise argparse.ArgumentTypeError(f"invalid bool value: {value!r} (expected True, true, False or false)")


class Blackmore:
    def __init__(self, name: str, functions: typing.Optional[typing.Iterable[Union["Blackmore", typing.Callable]]] = None):
        functions = functions or []
        self.name = name
        self.functions = dict([[f.__name__, f] for f in functions if not isinstance(f, Blackmore) and self._valid_function(f)])
        self.subcommands = dict([[f.__name__, f] for f in functions if isinstance(f, Blackmore)])

    def __call__(self, function: typing.Callable) -> typing.Callable:
        """
        Decorator form of registering a command:

            math = Blackmore("math")

            @math
            def add(x: int, y: int): ...

        The function is returned unchanged, so it stays directly callable.
        """
        if isinstance(function, Blackmore):
            self.subcommands[function.__name__] = function
            return function
        if not self._valid_function(function):
            raise TypeError(f"{function.__name__} must annotate all of its parameters")
        self.functions[function.__name__] = function
        return function

    def _valid_function(self, function: typing.Callable):
        """
        function has to be annotated
        """
        if os.environ.get("BLACKMORE_VALIDATE") == "0":
            return True

        if not hasattr(function, '__annotations__'):
            return False

        signature = inspect.signature(function)

        # Check that all parameters have type annotations
        for param in signature.parameters.values():
            if param.annotation is inspect.Parameter.empty:
                return False

        return True

    @property
    def __name__(self):
        return self.name.lower()

    def execute(self, cmd_name = None,parser = None, runner = None):
        if runner is not None:
            # e.g. WebRunner: hand the whole command tree to the runner instead of parsing argv
            return runner.run(self)

        if parser is None:
            parser = argparse.ArgumentParser(prog = self.name)
            parser.add_argument("cmd", help="command", choices=list(self.functions.keys()) + list(self.subcommands.keys()))
            args = parser.parse_known_args()
            cmd_name = args[0].cmd
        else:
            parser.add_argument(cmd_name, help="subcommand", choices=list(self.functions.keys()) + list(self.subcommands.keys()))
            args = parser.parse_known_args()
            cmd_name = getattr(args[0], cmd_name)

        if cmd_name in self.subcommands:
            # parser.add_argument("subcommand", help="subcommand", choices=self.functions.keys())
            return self.subcommands[cmd_name].execute(cmd_name, parser)
        function = self.functions[cmd_name]
        if isinstance(function, Blackmore):
            return function.execute()
        else:
            args = self.get_args(parser, function)
            params = {}
            for k, v in function.__annotations__.items():
                if k == "return":
                    continue  # the return annotation is not a command line argument
                if isinstance(v, EnumMeta):
                    params[k] = getattr(v, getattr(args, k))
                    continue
                else:
                    if hasattr(v, "__metadata__"):
                        if callable(v.__metadata__[0]):
                            params[k] = v.__metadata__[0]()
                            continue

                params[k] = getattr(args, k)

            # check if function is async
            if inspect.iscoroutinefunction(function):
                return asyncio.run(function(*params.values()))
            return function(*params.values())

    def get_args(self, parser, function):
        signature = inspect.signature(function)

        for k, v in signature.parameters.items():
            annotation : inspect.Parameter = v.annotation
            if hasattr(annotation, "__metadata__"):
               continue

            is_str_subclass = isinstance(annotation, type) and issubclass(annotation, str) and not issubclass(annotation, Enum)
            if annotation in [str, int, float, bool] or is_str_subclass:
                # a str subclass (e.g. DragDropPicture) is read from the command line like a str
                arg_type = _str_to_bool if annotation is bool else annotation
                if v.default is not inspect.Parameter.empty:
                    parser.add_argument(f"--{k}", type=arg_type, help=f"{k}", nargs='?', default=v.default)
                else:
                    parser.add_argument(k, type=arg_type, help=f"{k}")
            elif isinstance(v.annotation, EnumMeta):
                parser.add_argument(k, help=k, choices=v.annotation.__members__.keys())
            elif typing.get_origin(v) is typing.Union:
                if type(None) in typing.get_args(v):
                    parser.add_argument(k, type=annotation.__args__[0], nargs="?", help=f"{k}")
            else:
                raise TypeError(f"{annotation} is not supported")

        return parser.parse_args()

from functools import wraps

def parser(**kwargs):
    def decorator(f):
        f.__original_annotations__ = f.__annotations__.copy()
        for k, v in kwargs.items():
            f.__annotations__[k] = str
        @wraps(f)
        def wrapper(*args, **kwargs2):
            for k, v in kwargs.items():
                kwargs2[k] = kwargs[k](kwargs2[k])
            return f(*args, **kwargs2)
        return wrapper
    return decorator
