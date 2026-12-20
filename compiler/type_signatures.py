from __future__ import annotations

from abc import ABC
from dataclasses import dataclass, field
from enum import auto, StrEnum
from typing import List, Union


@dataclass(frozen=True)
class TypeSignature(ABC):
    pass


class BuiltInPrimitiveType(StrEnum):
    STRING = auto()
    INTEGER = auto()
    BOOLEAN = auto()
    NONE = auto()


@dataclass(frozen=True)
class CustomPrimitiveType(TypeSignature):
    name: str


@dataclass(frozen=True)
class TypeSignaturePrimitive(TypeSignature):
    name: Union[BuiltInPrimitiveType, CustomPrimitiveType]


@dataclass(frozen=True)
class TypeSignatureFunction(TypeSignature):
    params: List[TypeSignature]
    return_type: TypeSignature
    # Number of parameters taken from the left of the function name.
    # It describes how a name is applied (its "shape"), not what the function is,
    # so it does not take part in type equality.
    left_arity: int = field(default=0, compare=False)


@dataclass(frozen=True)
class TypeSignatureAny(TypeSignature):
    """Only used for the special built-ins ifElse and equal (there are no generics yet)."""
    pass


def type_to_str(sig: TypeSignature) -> str:
    if isinstance(sig, TypeSignaturePrimitive):
        if isinstance(sig.name, CustomPrimitiveType):
            return sig.name.name
        return sig.name.value.capitalize()
    if isinstance(sig, TypeSignatureFunction):
        params = [type_to_str(p) for p in sig.params]
        if sig.left_arity > 0:
            params.insert(sig.left_arity, "_")
        return f"({' '.join(params)} -> {type_to_str(sig.return_type)})"
    if isinstance(sig, TypeSignatureAny):
        return "Any"
    return str(sig)
