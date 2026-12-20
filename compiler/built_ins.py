from typing import Dict, Callable, List

from .errors import BehagolitError
from .expressions import PrimitiveExpression, PrimitiveFunction, Definition
from .type_signatures import TypeSignatureFunction, TypeSignaturePrimitive, BuiltInPrimitiveType, TypeSignature, \
    TypeSignatureAny

INTEGER = TypeSignaturePrimitive(BuiltInPrimitiveType.INTEGER)
STRING = TypeSignaturePrimitive(BuiltInPrimitiveType.STRING)
BOOLEAN = TypeSignaturePrimitive(BuiltInPrimitiveType.BOOLEAN)
NONE = TypeSignaturePrimitive(BuiltInPrimitiveType.NONE)
ANY = TypeSignatureAny()


def get_const_int(exp: PrimitiveExpression) -> int:
    assert isinstance(exp.value, int) and not isinstance(exp.value, bool)
    return exp.value


def get_const_str(exp: PrimitiveExpression) -> str:
    assert isinstance(exp.value, str)
    return exp.value


def get_const_bool(exp: PrimitiveExpression) -> bool:
    assert isinstance(exp.value, bool)
    return exp.value


def printline(text: PrimitiveExpression) -> PrimitiveExpression:
    print(get_const_str(text))
    return PrimitiveExpression(None)


def concat(a: PrimitiveExpression, b: PrimitiveExpression) -> PrimitiveExpression:
    return PrimitiveExpression(get_const_str(a) + get_const_str(b))


def inttostr(number: PrimitiveExpression) -> PrimitiveExpression:
    return PrimitiveExpression(str(get_const_int(number)))


def int_op(op: Callable[[int, int], object]) -> Callable[[PrimitiveExpression, PrimitiveExpression],
                                                         PrimitiveExpression]:
    def impl(a: PrimitiveExpression, b: PrimitiveExpression) -> PrimitiveExpression:
        try:
            result = op(get_const_int(a), get_const_int(b))
        except ZeroDivisionError as e:
            raise BehagolitError("Division by zero.") from e
        assert isinstance(result, (int, bool))
        return PrimitiveExpression(result)

    return impl


def bool_op(op: Callable[[bool, bool], bool]) -> Callable[[PrimitiveExpression, PrimitiveExpression],
                                                          PrimitiveExpression]:
    def impl(a: PrimitiveExpression, b: PrimitiveExpression) -> PrimitiveExpression:
        return PrimitiveExpression(op(get_const_bool(a), get_const_bool(b)))

    return impl


def logical_not(a: PrimitiveExpression) -> PrimitiveExpression:
    return PrimitiveExpression(not get_const_bool(a))


def equal(a: PrimitiveExpression, b: PrimitiveExpression) -> PrimitiveExpression:
    return PrimitiveExpression(a.value == b.value)


def fn(params: List[TypeSignature], ret: TypeSignature, left_arity: int = 0) -> TypeSignatureFunction:
    return TypeSignatureFunction(params, ret, left_arity)


def default_environment() -> Dict[str, Definition]:
    int_ops: Dict[str, Callable[[int, int], object]] = {
        "plus": lambda a, b: a + b,
        "minus": lambda a, b: a - b,
        "multiply": lambda a, b: a * b,
        "divide": lambda a, b: a // b,
        "modulo": lambda a, b: a % b,
        "less": lambda a, b: a < b,
        "greater": lambda a, b: a > b,
    }
    comparisons = {"less", "greater"}
    # Symbolic operators are infix (one parameter from the left, one from the right).
    symbols = {"+": "plus", "-": "minus", "*": "multiply", "/": "divide", "%": "modulo", "<": "less", ">": "greater"}

    env: Dict[str, Definition] = {
        "printLine": PrimitiveFunction({}, fn([STRING], NONE), ["message"], printline),
        "concat": PrimitiveFunction({}, fn([STRING, STRING], STRING), ["a", "b"], concat),
        "intToStr": PrimitiveFunction({}, fn([INTEGER], STRING), ["number"], inttostr),
        "equal": PrimitiveFunction({}, fn([ANY, ANY], BOOLEAN), ["a", "b"], equal),
        "==": PrimitiveFunction({}, fn([ANY, ANY], BOOLEAN, 1), ["a", "b"], equal),
        "not": PrimitiveFunction({}, fn([BOOLEAN], BOOLEAN), ["a"], logical_not),
        "and": PrimitiveFunction({}, fn([BOOLEAN, BOOLEAN], BOOLEAN, 1), ["a", "b"], bool_op(lambda a, b: a and b)),
        "or": PrimitiveFunction({}, fn([BOOLEAN, BOOLEAN], BOOLEAN, 1), ["a", "b"], bool_op(lambda a, b: a or b)),
    }
    for name, op in int_ops.items():
        ret = BOOLEAN if name in comparisons else INTEGER
        env[name] = PrimitiveFunction({}, fn([INTEGER, INTEGER], ret), ["a", "b"], int_op(op))
    for symbol, name in symbols.items():
        ret = BOOLEAN if name in comparisons else INTEGER
        env[symbol] = PrimitiveFunction({}, fn([INTEGER, INTEGER], ret, 1), ["a", "b"], int_op(int_ops[name]))
    return env


def built_in_types() -> Dict[str, TypeSignature]:
    """Types of all built-in names, including the special form ifElse (which the interpreter evaluates lazily)."""
    types: Dict[str, TypeSignature] = {}
    for name, definition in default_environment().items():
        assert isinstance(definition, PrimitiveFunction)
        types[name] = definition.type_sig
    types["ifElse"] = fn([BOOLEAN, ANY, ANY], ANY)
    return types
