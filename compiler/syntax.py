"""The syntax tree: types, expressions, and definitions, as produced by the parser."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple, Union

# `(line, column)` in the source, for error messages.
Position = Optional[Tuple[int, int]]


# --- Types

@dataclass(frozen=True)
class Type:
    pass


@dataclass(frozen=True)
class TypeName(Type):
    """A named type, possibly with type arguments, e.g., `Integer` or `List[Integer]`."""
    name: str
    args: Tuple[Type, ...] = ()


@dataclass(frozen=True)
class TypeVariable(Type):
    """`a` in a declaration is rigid: inside its definition, it stands for any type.
    The type checker uses flexible variables (named `?1`, `?2`, ...) for types it has yet to find out."""
    name: str
    flexible: bool = False


@dataclass(frozen=True)
class FunctionType(Type):
    """A function of one parameter. Functions of several parameters are curried: `(A, B -> C)` is
    `(A -> (B -> C))`. The effects happen when the function is called, e.g. {"Output"}. Lowercase names are effect
    variables (like type variables), flexible ones start with `?`."""
    param: Type
    result: Type
    effects: FrozenSet[str] = frozenset()


def function_type(params: List[Type], result: Type, effects: FrozenSet[str] = frozenset()) -> Type:
    """`(A, B -> C ! E)`: the effects happen when all parameters are given."""
    for param in reversed(params):
        result = FunctionType(param, result, effects)
        effects = frozenset()
    return result


INTEGER = TypeName("Integer")
STRING = TypeName("String")
BOOLEAN = TypeName("Boolean")
NONE = TypeName("None")

BUILT_IN_TYPES = ["Integer", "String", "Boolean", "None"]

KNOWN_EFFECTS = ["Input", "Output"]


def is_effect_variable(effect: str) -> bool:
    return effect[0].islower()


def is_flexible(effect: str) -> bool:
    return effect.startswith("?")


def effects_to_str(effects: FrozenSet[str]) -> str:
    shown = sorted(e for e in effects if not is_flexible(e))
    return f" ! {', '.join(shown)}" if shown else ""


def type_to_str(t: Type) -> str:
    if isinstance(t, TypeName):
        return f"{t.name}[{', '.join(map(type_to_str, t.args))}]" if t.args else t.name
    if isinstance(t, TypeVariable):
        return "?" if t.flexible else t.name
    if isinstance(t, FunctionType):
        # Pure curried functions are shown with several parameters: `(A, B -> C)`.
        params = [t.param]
        while not t.effects and isinstance(t.result, FunctionType):
            t = t.result
            params.append(t.param)
        return f"({', '.join(map(type_to_str, params))} -> {type_to_str(t.result)}{effects_to_str(t.effects)})"
    return str(t)


def type_variables(t: Type) -> FrozenSet[str]:
    """The names of the rigid type variables and effect variables in a type."""
    if isinstance(t, TypeVariable):
        return frozenset() if t.flexible else frozenset({t.name})
    if isinstance(t, TypeName):
        return frozenset().union(*map(type_variables, t.args))
    if isinstance(t, FunctionType):
        return type_variables(t.param) | type_variables(t.result) | {
            e for e in t.effects if is_effect_variable(e) and not is_flexible(e)}
    return frozenset()


def substitute(t: Type, mapping: Dict[str, Type]) -> Type:
    """Replaces rigid type variables. An effect variable `e` is replaced by the name of the variable it maps to."""
    if isinstance(t, TypeVariable):
        return t if t.flexible else mapping.get(t.name, t)
    if isinstance(t, TypeName):
        return TypeName(t.name, tuple(substitute(a, mapping) for a in t.args))
    if isinstance(t, FunctionType):
        effects = set()
        for effect in t.effects:
            replacement = mapping.get(effect)
            effects.add(replacement.name if isinstance(replacement, TypeVariable) else effect)
        return FunctionType(substitute(t.param, mapping), substitute(t.result, mapping), frozenset(effects))
    return t


def type_names(t: Type) -> List[TypeName]:
    """All named types used in a type, e.g., to check that they exist."""
    if isinstance(t, TypeName):
        return [t] + [n for a in t.args for n in type_names(a)]
    if isinstance(t, FunctionType):
        return type_names(t.param) + type_names(t.result)
    return []


# --- Expressions

@dataclass(frozen=True)
class Shape:
    """How a name is applied: `left` (0 or 1) parameters from the left of the name, `right` ones from its right.
    `40 plus2 2` has the shape (1, 1), `xs sum` (1, 0), `square 3` (0, 1), and a plain value (0, 0)."""
    left: int
    right: int


VALUE = Shape(0, 0)


@dataclass(frozen=True)
class Expression:
    position: Position = field(default=None, compare=False, repr=False, kw_only=True)
    # The source code of the expression, for error messages.
    source: str = field(default="", compare=False, repr=False, kw_only=True)


@dataclass(frozen=True)
class Literal(Expression):
    value: Union[int, str, bool, None]


@dataclass(frozen=True)
class Variable(Expression):
    name: str


@dataclass(frozen=True)
class Call(Expression):
    """`function` applied to `args`. Functions are curried, so fewer arguments give a partial application,
    and more arguments are passed on to the function that is returned."""
    function: Expression
    args: Tuple[Expression, ...]


@dataclass(frozen=True)
class Parameter:
    name: str
    type: Optional[Type] = None
    # From the `_` in the type annotation, e.g., `f:(Integer _ Integer -> Integer)` is used infix.
    shape: Shape = VALUE
    position: Position = field(default=None, compare=False, repr=False, kw_only=True)


@dataclass(frozen=True)
class Lambda(Expression):
    """`\\x y -> body`. A section like `* 2` is the lambda `\\# -> # * 2`."""
    params: Tuple[Parameter, ...]
    body: Expression


@dataclass(frozen=True)
class Sequence(Expression):
    """`first ; second` evaluates `first` (for its effects), then `second`."""
    first: Expression
    second: Expression


@dataclass(frozen=True)
class Let(Expression):
    """`name = value`, as a step: `value` is evaluated once, and `body` (the steps after it) can use it as `name`."""
    name: str
    value: Expression
    body: Expression


@dataclass(frozen=True)
class Guard(Expression):
    """`| condition -> value | ... | else -> otherwise`: the value of the first case whose condition is true."""
    cases: Tuple[Tuple[Expression, Expression], ...]
    otherwise: Expression


@dataclass(frozen=True)
class ConstructorPattern:
    """`Constructor field1 field2` in a pattern: matches a value made with `Constructor` whose fields match. A field
    is a name (which matches anything, and names it), `_` (matches anything), a literal (matches an equal value), or
    a constructor pattern. Without fields, it matches any value made with the constructor."""
    constructor: str
    fields: Tuple[PatternField, ...]
    position: Position
    source: str


@dataclass(frozen=True)
class LiteralPattern:
    value: Union[int, str, bool]
    position: Position


WILDCARD = "_"

PatternField = Union[str, ConstructorPattern, LiteralPattern]


def pattern_names(pattern: ConstructorPattern) -> List[str]:
    """The names a pattern gives to (parts of) the value, in order."""
    names: List[str] = []
    for f in pattern.fields:
        if isinstance(f, ConstructorPattern):
            names.extend(pattern_names(f))
        elif isinstance(f, str) and f != WILDCARD:
            names.append(f)
    return names


def describe_pattern(pattern: PatternField, nested: bool = False) -> str:
    if isinstance(pattern, str):
        return pattern
    if isinstance(pattern, LiteralPattern):
        return describe(Literal(pattern.value))
    if not pattern.fields:
        return pattern.constructor
    text = " ".join([pattern.constructor, *(describe_pattern(f, True) for f in pattern.fields)])
    return f"({text})" if nested else text


@dataclass(frozen=True)
class Pattern(Expression):
    """`subject is Constructor field1 field2`, as the condition of a case of a guard: true if `subject` matches the
    pattern. The value of the case can use the names of the pattern."""
    subject: Expression
    pattern: ConstructorPattern


SECTION_PARAMETER = "#"


def describe(exp: Expression) -> str:
    """The fully parenthesized form of an expression, e.g., `(+ 1 (* 2 3))`, to show how it was parsed."""
    if isinstance(exp, Literal):
        if exp.value is None:
            return "none"
        if isinstance(exp.value, bool):
            return str(exp.value).lower()
        return f'"{exp.value}"' if isinstance(exp.value, str) else str(exp.value)
    if isinstance(exp, Variable):
        return exp.name
    if isinstance(exp, Call):
        return f"({' '.join(describe(e) for e in [exp.function, *exp.args])})"
    if isinstance(exp, Lambda):
        return f"(\\{' '.join(p.name for p in exp.params)} -> {describe(exp.body)})"
    if isinstance(exp, Sequence):
        return f"({describe(exp.first)} ; {describe(exp.second)})"
    if isinstance(exp, Let):
        return f"({exp.name} = {describe(exp.value)} ; {describe(exp.body)})"
    if isinstance(exp, Pattern):
        return f"{describe(exp.subject)} is {describe_pattern(exp.pattern)}"
    if isinstance(exp, Guard):
        cases = " ".join(f"| {describe(c)} -> {describe(v)}" for c, v in exp.cases)
        return f"({cases} | else -> {describe(exp.otherwise)})"
    return str(exp)


# --- Definitions

@dataclass
class Definition:
    """`name:Type ! Effects param:Type _ param:Type = body`, with sub-definitions in `where`.
    Without parameters, it's a constant.
    Built-in definitions have no body, but an implementation in Python (`impl`)."""
    name: str
    params: List[Parameter]
    result_type: Type
    effects: FrozenSet[str]
    body: Optional[Expression]
    shape: Shape = VALUE
    where: Dict[str, Definition] = field(default_factory=dict)
    line: Optional[int] = None
    impl: Optional[Callable[..., Any]] = None
    # A lazy built-in gets its arguments as functions without parameters, and evaluates only those it needs.
    lazy: bool = False

    @property
    def type(self) -> Type:
        return function_type([p.type for p in self.params if p.type is not None], self.result_type, self.effects)


@dataclass(frozen=True)
class Constructor:
    name: str
    fields: List[Tuple[str, Type]]


@dataclass(frozen=True)
class TypeDefinition:
    """`List[a] := Empty | Node head:a tail:List[a]`. A struct is a type with one constructor."""
    name: str
    params: List[str]
    constructors: List[Constructor]
    line: Optional[int] = None

    @property
    def type(self) -> TypeName:
        return TypeName(self.name, tuple(TypeVariable(p) for p in self.params))


TypeDefinitions = Dict[str, TypeDefinition]
