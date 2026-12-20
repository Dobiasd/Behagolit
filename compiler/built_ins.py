"""The built-in functions, implemented in Python."""

import sys
from typing import TYPE_CHECKING, Callable, Dict, FrozenSet, List

if TYPE_CHECKING:
    from .type_checking import TypeDefinitions

from .errors import BehagolitError
from .expressions import PrimitiveFunction, Definition, Constant, Call, Variable
from .interpreting import Value, Thunk, StructValue, Function, as_function, equal
from .type_signatures import TypeSignatureFunction, TypeSignaturePrimitive, TypeSignature, TypeVariable

INTEGER = TypeSignaturePrimitive("Integer")
STRING = TypeSignaturePrimitive("String")
BOOLEAN = TypeSignaturePrimitive("Boolean")
NONE = TypeSignaturePrimitive("None")
INPUT = frozenset({"Input"})
OUTPUT = frozenset({"Output"})
A = TypeVariable("a")
B = TypeVariable("b")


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
    print(as_str(text))
    return None


def int_op(op: Callable[[int, int], int | bool]) -> Callable[[Value, Value], Value]:
    def impl(a: Value, b: Value) -> Value:
        try:
            return op(as_int(a), as_int(b))
        except ZeroDivisionError as e:
            raise BehagolitError("Division by zero.") from e

    return impl


def if_else(condition: Thunk, then_value: Thunk, else_value: Thunk) -> Value:
    return then_value.force() if as_bool(condition.force()) else else_value.force()


def then(first: Thunk, second: Thunk) -> Value:
    first.force()
    return second.force()


def logical_and(a: Thunk, b: Thunk) -> Value:
    return as_bool(a.force()) and as_bool(b.force())


def logical_or(a: Thunk, b: Thunk) -> Value:
    return as_bool(a.force()) or as_bool(b.force())


def read_line() -> Value:
    line = sys.stdin.readline()
    if not line:
        raise BehagolitError("`readLine`: There is no more input.")
    return line.removesuffix("\n")


def read_lines() -> Value:
    """A lazy list (`Node`s from the prelude) of the remaining lines. Each line is read when it's needed."""
    line = sys.stdin.readline()
    if not line:
        return None
    return StructValue("Node", {"head": Thunk.of(line.removesuffix("\n")), "tail": Thunk(read_lines)})


def str_to_int(text: Value) -> Value:
    try:
        return int(as_str(text).strip())
    except ValueError:
        raise BehagolitError(f"`strToInt`: \"{as_str(text)}\" is not an integer.") from None


def built_in_constant(name: str, type_sig: TypeSignature, effects: FrozenSet[str],
                      impl: Callable[[], Value]) -> Dict[str, Definition]:
    """A constant implemented in Python, as a call of a hidden function without parameters.
    (`#` can't be in a name written by the user.)"""
    hidden = f"#{name}"
    return {
        hidden: PrimitiveFunction({}, fn([], type_sig, effects=effects), [], impl),
        name: Constant({}, Call(Variable(hidden), []), type_sig, effects=effects),
    }


def fn(params: List[TypeSignature], ret: TypeSignature, left_arity: int = 0,
       effects: FrozenSet[str] = frozenset()) -> TypeSignatureFunction:
    return TypeSignatureFunction(params, ret, left_arity, effects)


def default_environment() -> Dict[str, Definition]:
    int_ops: Dict[str, Callable[[int, int], int | bool]] = {
        "plus": lambda a, b: a + b,
        "minus": lambda a, b: a - b,
        "multiply": lambda a, b: a * b,
        "divide": lambda a, b: a // b,
        "modulo": lambda a, b: a % b,
        "less": lambda a, b: a < b,
        "greater": lambda a, b: a > b,
        "lessOrEqual": lambda a, b: a <= b,
        "greaterOrEqual": lambda a, b: a >= b,
    }
    comparisons = {"less", "greater", "lessOrEqual", "greaterOrEqual"}
    # Symbolic operators are infix (one parameter from the left, one from the right).
    symbols = {"+": "plus", "-": "minus", "*": "multiply", "/": "divide", "%": "modulo", "<": "less", ">": "greater",
               "<=": "lessOrEqual", ">=": "greaterOrEqual"}

    env: Dict[str, Definition] = {
        "printLine": PrimitiveFunction({}, fn([STRING], NONE, effects=OUTPUT), ["message"], print_line),
        **built_in_constant("readLine", STRING, INPUT, read_line),
        **built_in_constant("readLines", TypeSignaturePrimitive("List", (STRING,)), INPUT, read_lines),
        "strToInt": PrimitiveFunction({}, fn([STRING], INTEGER), ["text"], str_to_int),
        # `a then b` evaluates `a` (for its effects), then `b`.
        "then": PrimitiveFunction({}, fn([A, B], B, 1), ["first", "second"], then, lazy=True),
        "concat": PrimitiveFunction({}, fn([STRING, STRING], STRING), ["a", "b"],
                                    lambda a, b: as_str(a) + as_str(b)),
        "intToStr": PrimitiveFunction({}, fn([INTEGER], STRING), ["number"], lambda n: str(as_int(n))),
        "equal": PrimitiveFunction({}, fn([A, A], BOOLEAN), ["a", "b"], equal),
        "==": PrimitiveFunction({}, fn([A, A], BOOLEAN, 1), ["a", "b"], equal),
        "not": PrimitiveFunction({}, fn([BOOLEAN], BOOLEAN), ["a"], lambda a: not as_bool(a)),
        "!=": PrimitiveFunction({}, fn([A, A], BOOLEAN, 1), ["a", "b"], lambda a, b: not equal(a, b)),
        "&&": PrimitiveFunction({}, fn([BOOLEAN, BOOLEAN], BOOLEAN, 1), ["a", "b"], logical_and, lazy=True),
        "||": PrimitiveFunction({}, fn([BOOLEAN, BOOLEAN], BOOLEAN, 1), ["a", "b"], logical_or, lazy=True),
        "++": PrimitiveFunction({}, fn([STRING, STRING], STRING, 1), ["a", "b"], lambda a, b: as_str(a) + as_str(b)),
        "ifElse": PrimitiveFunction({}, fn([BOOLEAN, A, A], A), ["condition", "then", "else"], if_else,
                                    lazy=True),
    }
    for name, op in int_ops.items():
        ret = BOOLEAN if name in comparisons else INTEGER
        env[name] = PrimitiveFunction({}, fn([INTEGER, INTEGER], ret), ["a", "b"], int_op(op))
    for symbol, name in symbols.items():
        ret = BOOLEAN if name in comparisons else INTEGER
        env[symbol] = PrimitiveFunction({}, fn([INTEGER, INTEGER], ret, 1), ["a", "b"], int_op(int_ops[name]))
    return env


def built_in_types() -> Dict[str, TypeSignature]:
    return {name: definition.type_sig for name, definition in default_environment().items()
            if isinstance(definition, (PrimitiveFunction, Constant))}


def struct_constructor(type_name: str, field_names: List[str]) -> Callable[..., Value]:
    """Fields are lazy, so structs can describe infinite data."""

    def construct(*args: Thunk) -> Value:
        return StructValue(type_name, dict(zip(field_names, args)))

    return construct


def union_matcher(union_name: str, options: List[TypeSignature], kinds: List[str],
                  types: "TypeDefinitions") -> Callable[..., Value]:
    """See `parsing.union_match`."""

    def is_option(value: Value, option: TypeSignature) -> bool:
        if isinstance(option, TypeSignatureFunction):
            return isinstance(value, Function)
        if not isinstance(option, TypeSignaturePrimitive):
            return False
        checks: Dict[str, Callable[[Value], bool]] = {
            "None": lambda v: v is None,
            "Integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
            "String": lambda v: isinstance(v, str),
            "Boolean": lambda v: isinstance(v, bool),
        }
        if option.name in checks:
            return checks[option.name](value)
        definition = types[option.name]
        if definition.options is not None:
            return any(is_option(value, o) for o in definition.options)
        return isinstance(value, StructValue) and value.type_name == option.name

    def match(value: Thunk, *branches: Thunk) -> Value:
        forced = value.force()
        for option, kind, branch in zip(options, kinds, branches):
            if is_option(forced, option):
                if kind == "value":
                    return branch.force()
                function = as_function(branch.force())
                if kind == "fields":
                    assert isinstance(forced, StructValue)
                    return function.apply(list(forced.fields.values()))
                return function.apply([Thunk.of(forced)])
        raise BehagolitError(f"`{union_name}.match`: The value is none of the options.")

    return match


def struct_accessor(type_name: str, field_name: str) -> Callable[[Value], Value]:
    def access(struct: Value) -> Value:
        if not isinstance(struct, StructValue):
            shown = "none" if struct is None else repr(struct)
            raise BehagolitError(f"`{type_name}.{field_name}` expects {type_name}, but got {shown}.")
        return struct.fields[field_name].force()

    return access
