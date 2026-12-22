"""The values a running program works with."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, List, Sequence, Tuple, Union

from .errors import BehagolitError


@dataclass(frozen=True, eq=False)
class Data:
    """A value of a user-defined type, e.g. `Node 1 Empty`. `index` is the position of the constructor in the type
    definition, which orders the values of a type (`Empty < Node 1 Empty`)."""
    constructor: str
    fields: Tuple[Value, ...]
    index: int = 0


class Function(ABC):
    arity: int

    @abstractmethod
    def call(self, args: Sequence[Value]) -> Value:
        """Calls the function with exactly `arity` arguments."""


Value = Union[None, bool, int, str, Data, Function]

# A lazy built-in gets its arguments like this, so it evaluates only the ones it needs.
Thunk = Callable[[], Value]


class Primitive(Function):
    def __init__(self, name: str, arity: int, impl: Callable[..., Value], lazy: bool = False) -> None:
        self.name = name
        self.arity = arity
        self.impl = impl
        self.lazy = lazy

    def call(self, args: Sequence[Value]) -> Value:
        if self.lazy:
            return self.impl(*[(lambda v=arg: v) for arg in args])
        return self.impl(*args)


class Partial(Function):
    """A function with some of its arguments given."""

    def __init__(self, function: Function, given: List[Value]) -> None:
        self.function = function
        self.given = given
        self.arity = function.arity - len(given)

    def call(self, args: Sequence[Value]) -> Value:
        return self.function.call([*self.given, *args])


def apply(function: Value, args: Sequence[Value]) -> Value:
    """Functions are curried: fewer arguments give a partial application, more are passed on to the result."""
    args = list(args)
    while args:
        if not isinstance(function, Function):
            raise BehagolitError(f"Can't apply a {type(function).__name__} to arguments.")
        if len(args) < function.arity:
            return Partial(function, args)
        now, args = args[:function.arity], args[function.arity:]
        function = function.call(now)
    return function


def show(value: Value, nested: bool = False) -> str:
    """A value as it would be written in a program, e.g., `[1, 2]`, `"a"`, or `Point 1 2`."""
    if value is None:
        return "none"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
        return f'"{escaped}"'
    if isinstance(value, Function):
        return "<function>"
    if value.constructor in ("Node", "Empty"):  # a `List` of the prelude
        items: List[str] = []
        while value.constructor == "Node":
            items.append(show(value.fields[0]))
            value = value.fields[1]
            assert isinstance(value, Data)
        return f"[{', '.join(items)}]"
    if not value.fields:
        return value.constructor
    text = " ".join([value.constructor, *(show(field, nested=True) for field in value.fields)])
    return f"({text})" if nested else text


def compare(a: Value, b: Value) -> int:
    """-1, 0 or 1. Values of a type are ordered by their constructors (in the order of the type definition), then by
    their fields, from the first one. So lists are ordered like words in a dictionary, and `false < true`."""
    if isinstance(a, Function) or isinstance(b, Function):
        raise BehagolitError("Functions can't be compared.")
    if isinstance(a, Data) and isinstance(b, Data):
        if a.index != b.index:
            return -1 if a.index < b.index else 1
        for x, y in zip(a.fields, b.fields):
            result = compare(x, y)
            if result != 0:
                return result
        return 0
    if a is None or b is None:
        return 0
    assert type(a) is type(b), (a, b)
    return -1 if a < b else 1 if a > b else 0  # type: ignore[operator]


def equal(a: Value, b: Value) -> bool:
    if isinstance(a, Function) or isinstance(b, Function):
        raise BehagolitError("Functions can't be compared.")
    if isinstance(a, Data) and isinstance(b, Data):
        return a.constructor == b.constructor and all(equal(x, y) for x, y in zip(a.fields, b.fields))
    return type(a) is type(b) and a == b
