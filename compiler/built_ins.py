"""The built-in functions, implemented in Python."""

import sys
from dataclasses import dataclass
from typing import Callable, Dict, FrozenSet, List, TextIO

from .errors import BehagolitError
from .syntax import Definition, Parameter, Type, TypeName, TypeVariable, Shape, INTEGER, STRING, BOOLEAN, NONE, \
    VALUE
from .values import Data, Value, Thunk, compare, equal, show

INPUT = frozenset({"Input"})
OUTPUT = frozenset({"Output"})
A = TypeVariable("a")


@dataclass
class IO:
    stdin: TextIO
    stdout: TextIO


# Where `printLine` writes to and `readLine` reads from. `running.run_source` sets it.
io = IO(sys.stdin, sys.stdout)


def as_int(value: Value) -> int:
    assert isinstance(value, int) and not isinstance(value, bool)
    return value


def as_str(value: Value) -> str:
    assert isinstance(value, str)
    return value


def as_bool(value: Value) -> bool:
    assert isinstance(value, bool)
    return value


def print_line(text: Value) -> Value:
    io.stdout.write(as_str(text) + "\n")
    return None


def read_line() -> Value:
    line = io.stdin.readline()
    if not line:
        raise BehagolitError("`readLine`: There is no more input.")
    return line.removesuffix("\n")


def read_lines() -> Value:
    """All remaining lines, as a `List[String]` from the prelude."""
    return to_list([line.removesuffix("\n") for line in io.stdin.readlines()])


def to_list(items: List[Value]) -> Value:
    """A Python list as a `List` from the prelude."""
    result: Value = Data("Empty", (), 0)
    for item in reversed(items):
        result = Data("Node", (item, result), 1)
    return result


def str_to_int(text: Value) -> Value:
    try:
        return int(as_str(text).strip())
    except ValueError:
        raise BehagolitError(f"`strToInt`: \"{as_str(text)}\" is not an integer.") from None


def split(text: Value, separator: Value) -> Value:
    if not as_str(separator):
        raise BehagolitError("`split`: The separator is empty. (`characters` splits a string into its characters.)")
    return to_list([part for part in as_str(text).split(as_str(separator)) if part])


def fail(message: Value) -> Value:
    raise BehagolitError(as_str(message))


def int_op(op: Callable[[int, int], int]) -> Callable[[Value, Value], Value]:
    def impl(a: Value, b: Value) -> Value:
        try:
            return op(as_int(a), as_int(b))
        except ZeroDivisionError as e:
            raise BehagolitError("Division by zero.") from e

    return impl


def comparison(test: Callable[[int], bool]) -> Callable[[Value, Value], Value]:
    return lambda a, b: test(compare(a, b))


def if_else(condition: Thunk, then_value: Thunk, else_value: Thunk) -> Value:
    return then_value() if as_bool(condition()) else else_value()


def logical_and(a: Thunk, b: Thunk) -> Value:
    return as_bool(a()) and as_bool(b())


def logical_or(a: Thunk, b: Thunk) -> Value:
    return as_bool(a()) or as_bool(b())


def function(name: str, params: List[Type], result: Type, impl: Callable[..., Value], infix: bool = False,
             effects: FrozenSet[str] = frozenset(), lazy: bool = False, postfix: bool = False) -> Definition:
    left = 1 if infix or postfix else 0
    return Definition(name, [Parameter(f"p{i}", t) for i, t in enumerate(params)], result, effects, None,
                      Shape(left, len(params) - left), impl=impl, lazy=lazy)


def constant(name: str, t: Type, impl: Callable[[], Value], effects: FrozenSet[str]) -> Definition:
    return Definition(name, [], t, effects, None, VALUE, impl=impl)


def built_ins() -> Dict[str, Definition]:
    int_ops: Dict[str, Callable[[int, int], int]] = {
        "plus": lambda a, b: a + b,
        "minus": lambda a, b: a - b,
        "multiply": lambda a, b: a * b,
        "divide": lambda a, b: a // b,
        "modulo": lambda a, b: a % b,
    }
    # Comparisons work for values of any type (but both of the same type), see `compare`.
    comparisons: Dict[str, Callable[[int], bool]] = {
        "less": lambda c: c < 0,
        "greater": lambda c: c > 0,
        "lessOrEqual": lambda c: c <= 0,
        "greaterOrEqual": lambda c: c >= 0,
    }
    # Operators are infix (one parameter from the left, one from the right).
    symbols = {"+": "plus", "-": "minus", "*": "multiply", "/": "divide", "%": "modulo"}
    comparison_symbols = {"<": "less", ">": "greater", "<=": "lessOrEqual", ">=": "greaterOrEqual"}
    definitions = [
        function("printLine", [STRING], NONE, print_line, effects=OUTPUT),
        constant("readLine", STRING, read_line, INPUT),
        constant("readLines", TypeName("List", (STRING,)), read_lines, INPUT),
        function("strToInt", [STRING], INTEGER, str_to_int, postfix=True),
        function("intToStr", [INTEGER], STRING, lambda n: str(as_int(n)), postfix=True),
        # Any value as it would be written in a program: `[1, 2] show` is "[1, 2]", `"a" show` is "\"a\"".
        function("show", [A], STRING, show, postfix=True),
        function("characters", [STRING], TypeName("List", (STRING,)), lambda s: to_list(list(as_str(s))),
                 postfix=True),
        # `"a b" split " "` is the list "a", "b". Empty parts are left out.
        function("split", [STRING, STRING], TypeName("List", (STRING,)), split, infix=True),
        function("concat", [STRING, STRING], STRING, lambda a, b: as_str(a) + as_str(b)),
        function("++", [STRING, STRING], STRING, lambda a, b: as_str(a) + as_str(b), infix=True),
        function("equal", [A, A], BOOLEAN, equal),
        function("==", [A, A], BOOLEAN, equal, infix=True),
        function("!=", [A, A], BOOLEAN, lambda a, b: not equal(a, b), infix=True),
        # Stops the program with an error, for cases that can't happen if the program is right.
        function("fail", [STRING], A, fail),
        function("not", [BOOLEAN], BOOLEAN, lambda a: not as_bool(a)),
        # Lazy: they evaluate only the arguments they need.
        function("&&", [BOOLEAN, BOOLEAN], BOOLEAN, logical_and, infix=True, lazy=True),
        function("||", [BOOLEAN, BOOLEAN], BOOLEAN, logical_or, infix=True, lazy=True),
        function("ifElse", [BOOLEAN, A, A], A, if_else, lazy=True),
    ]
    for name, op in int_ops.items():
        definitions.append(function(name, [INTEGER, INTEGER], INTEGER, int_op(op)))
    for symbol, name in symbols.items():
        definitions.append(function(symbol, [INTEGER, INTEGER], INTEGER, int_op(int_ops[name]), infix=True))
    for name, test in comparisons.items():
        definitions.append(function(name, [A, A], BOOLEAN, comparison(test)))
    for symbol, name in comparison_symbols.items():
        definitions.append(function(symbol, [A, A], BOOLEAN, comparison(comparisons[name]), infix=True))
    return {d.name: d for d in definitions}
