from __future__ import annotations

from abc import ABC
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple, Union

from .type_signatures import TypeSignature, TypeSignatureFunction


@dataclass(frozen=True)
class Definition(ABC):
    sub_definitions: Dict[str, Definition]
    # The source line, only for error messages. It does not take part in comparisons.
    line: int = field(default=0, compare=False, repr=False, kw_only=True)


@dataclass(frozen=True)
class Constant(Definition):
    expression: Expression
    type_sig: TypeSignature
    # Side effects of evaluating the constant. An effectful constant is evaluated each time it is used.
    effects: FrozenSet[str] = field(default=frozenset(), kw_only=True)


@dataclass(frozen=True)
class CompoundFunction(Definition):
    type_sig: TypeSignatureFunction
    parameters: List[str]
    body: Expression


@dataclass(frozen=True)
class PrimitiveFunction(Definition):
    """A function implemented in Python. It gets the values of its arguments,
    or, if it is lazy, their thunks (see interpreting.py)."""
    type_sig: TypeSignatureFunction
    parameters: List[str]
    impl: Callable[..., Any]
    lazy: bool = field(default=False, kw_only=True)
    # Its parameters that are functions accept every effect, and a call has the effects of those arguments.
    # (Only for `U.match`, see parsing.union_match.)
    passes_effects: bool = field(default=False, kw_only=True)


@dataclass(frozen=True)
class Expression(ABC):
    # (line, column) in the source, only for error messages. It does not take part in comparisons.
    position: Optional[Tuple[int, int]] = field(default=None, compare=False, repr=False, kw_only=True)


@dataclass(frozen=True)
class PrimitiveExpression(Expression):
    """A literal."""
    value: Union[None, str, bool, int]


@dataclass(frozen=True)
class Call(Expression):
    operator: Expression
    operands: Sequence[Expression]


@dataclass(frozen=True)
class Variable(Expression):
    name: str


@dataclass(frozen=True)
class Juxtaposition(Expression):
    """Unresolved sequence of atoms as written in the source, e.g. `xs map square sum`.
    The ubiquefix resolution turns it into (partial) calls."""
    atoms: Sequence[Expression]


@dataclass(frozen=True)
class Parenthesized(Expression):
    """An atom written in parentheses. `(plus)` strips the fixity of a name."""
    inner: Expression


@dataclass(frozen=True)
class PartialCall(Expression):
    """A partial application. Operands are in declared parameter order, None marks a still open parameter."""
    operator: Expression
    operands: Sequence[Optional[Expression]]


@dataclass(frozen=True)
class Section(Expression):
    """An expression with missing left arguments, e.g. `(% 3 == 0)`. They become its parameters."""
    parameters: List[str]
    body: Expression
