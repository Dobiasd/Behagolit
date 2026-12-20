from typing import Dict, Set, Optional

from .expressions import PrimitiveExpression
from .type_signatures import TypeSignatureFunction, TypeSignaturePrimitive, TypeSignature, BuiltInPrimitiveType, \
    TypeSignatureAny

# Maps each union type to the set of its options.
TypeAliases = Dict[TypeSignaturePrimitive, Set[TypeSignaturePrimitive]]


class TypeCheckException(Exception):
    pass


def type_assert(condition: bool, error_msg: str) -> None:
    if not condition:
        raise TypeCheckException(error_msg)


def options_of(type_aliases: TypeAliases, sig: TypeSignaturePrimitive) -> Set[TypeSignaturePrimitive]:
    return type_aliases.get(sig, {sig})


def is_compatible(type_aliases: TypeAliases, actual: TypeSignature, expected: TypeSignature) -> bool:
    """Checks if a value of type `actual` may be used where `expected` is wanted.
    - An option of a union can be used where the union is wanted.
    - A union can be used where a union with (at least) the same options is wanted.
    - Loosely (as before), a union can be used where one of its options is wanted, which can fail at runtime.
      (There's no pattern matching yet to narrow a union safely.)"""
    if isinstance(actual, TypeSignatureAny) or isinstance(expected, TypeSignatureAny):
        return True
    if isinstance(actual, TypeSignaturePrimitive) and isinstance(expected, TypeSignaturePrimitive):
        if actual == expected:
            return True
        actual_options = options_of(type_aliases, actual)
        expected_options = options_of(type_aliases, expected)
        if len(actual_options) > 1 and len(expected_options) > 1:
            return actual_options <= expected_options
        return len(actual_options & expected_options) > 0
    if isinstance(actual, TypeSignatureFunction) and isinstance(expected, TypeSignatureFunction):
        return len(actual.params) == len(expected.params) \
            and all(is_compatible(type_aliases, e, a) for a, e in zip(actual.params, expected.params)) \
            and is_compatible(type_aliases, actual.return_type, expected.return_type)
    return False


def join_types(type_aliases: TypeAliases, a: TypeSignature, b: TypeSignature) -> Optional[TypeSignature]:
    """The type that can hold values of both a and b (e.g., for the two branches of ifElse)."""
    if isinstance(a, TypeSignatureAny):
        return b
    if isinstance(b, TypeSignatureAny) or a == b:
        return a
    if isinstance(a, TypeSignaturePrimitive) and isinstance(b, TypeSignaturePrimitive):
        a_options = options_of(type_aliases, a)
        b_options = options_of(type_aliases, b)
        for union, options in type_aliases.items():
            if a_options <= options and b_options <= options:
                return union
    return None


def derive_type(exp: PrimitiveExpression) -> TypeSignaturePrimitive:
    if exp.value is None:
        return TypeSignaturePrimitive(BuiltInPrimitiveType.NONE)
    if isinstance(exp.value, bool):
        return TypeSignaturePrimitive(BuiltInPrimitiveType.BOOLEAN)
    if isinstance(exp.value, int):
        return TypeSignaturePrimitive(BuiltInPrimitiveType.INTEGER)
    if isinstance(exp.value, str):
        return TypeSignaturePrimitive(BuiltInPrimitiveType.STRING)
    raise TypeCheckException(f"Can not derive type of {exp}")
