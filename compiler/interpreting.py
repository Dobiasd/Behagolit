"""Evaluates resolved definitions lazily (call-by-need), with lexical scoping.

Arguments are passed as thunks, which are evaluated at most once, when their value is needed.
Built-in functions force their arguments, except the lazy ones (e.g., `ifElse`).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Union

from .errors import BehagolitError
from .expressions import Expression, Call, PrimitiveExpression, Variable, CompoundFunction, PrimitiveFunction, \
    Constant, Definition, PartialCall, Section, Juxtaposition, Parenthesized


class Function(ABC):
    @abstractmethod
    def apply(self, args: Sequence[Thunk]) -> Value:
        ...


@dataclass(eq=False)
class StructValue:
    type_name: str
    fields: Dict[str, Thunk]


Value = Union[None, bool, int, str, StructValue, Function]


class Thunk:
    """A value that is computed when it's needed for the first time."""
    __slots__ = ("compute", "value", "done", "memoize")

    def __init__(self, compute: Optional[Callable[[], Value]], value: Value = None, memoize: bool = True) -> None:
        self.compute = compute
        self.value = value
        self.done = compute is None
        # An effectful constant is evaluated each time it is used, so its effects happen each time.
        self.memoize = memoize

    @staticmethod
    def of(value: Value) -> Thunk:
        return Thunk(None, value)

    def force(self) -> Value:
        if not self.memoize:
            assert self.compute is not None
            return self.compute()
        if not self.done:
            if self.compute is None:
                raise BehagolitError("A value depends on itself (infinite loop).")
            compute, self.compute = self.compute, None  # also releases the captured environment
            self.value = compute()
            self.done = True
        return self.value


class Environment:
    def __init__(self, names: Dict[str, Thunk], parent: Optional[Environment] = None) -> None:
        self.names = names
        self.parent = parent

    def lookup(self, name: str) -> Thunk:
        env: Optional[Environment] = self
        while env is not None:
            if name in env.names:
                return env.names[name]
            env = env.parent
        raise RuntimeError(f"Unknown name `{name}` at runtime.")


class Closure(Function):
    def __init__(self, parameters: List[str], body: Expression, sub_definitions: Dict[str, Definition],
                 env: Environment) -> None:
        self.parameters = parameters
        self.body = body
        self.sub_definitions = sub_definitions
        self.env = env

    def apply(self, args: Sequence[Thunk]) -> Value:
        frame = Environment(dict(zip(self.parameters, args)), self.env)
        bind_definitions(self.sub_definitions, frame)
        return evaluate(self.body, frame)


class BuiltIn(Function):
    def __init__(self, definition: PrimitiveFunction) -> None:
        self.definition = definition

    def apply(self, args: Sequence[Thunk]) -> Value:
        result: Value = self.definition.impl(*args) if self.definition.lazy \
            else self.definition.impl(*[arg.force() for arg in args])
        return result


class Partial(Function):
    """A function with some arguments given. `None` marks the open parameters, filled from left to right."""

    def __init__(self, function: Function, slots: List[Optional[Thunk]]) -> None:
        self.function = function
        self.slots = slots

    def apply(self, args: Sequence[Thunk]) -> Value:
        remaining = iter(args)
        return self.function.apply([next(remaining) if slot is None else slot for slot in self.slots])


def as_function(value: Value) -> Function:
    assert isinstance(value, Function), f"Not a function: {value}"
    return value


def evaluate(exp: Expression, env: Environment) -> Value:
    """Evaluates an expression until its outermost value is known (its arguments may stay unevaluated)."""
    if isinstance(exp, PrimitiveExpression):
        return exp.value
    if isinstance(exp, Variable):
        return env.lookup(exp.name).force()
    if isinstance(exp, Call):
        function = as_function(evaluate(exp.operator, env))
        return function.apply([delay(operand, env) for operand in exp.operands])
    if isinstance(exp, PartialCall):
        function = as_function(evaluate(exp.operator, env))
        return Partial(function, [None if operand is None else delay(operand, env) for operand in exp.operands])
    if isinstance(exp, Section):
        return Closure(exp.parameters, exp.body, {}, env)
    if isinstance(exp, (Juxtaposition, Parenthesized)):
        raise RuntimeError("Expression has to be resolved (check_types) before it can be evaluated.")
    raise RuntimeError(f"Unknown expression type to evaluate: {exp}")


def delay(exp: Expression, env: Environment) -> Thunk:
    if isinstance(exp, PrimitiveExpression):
        return Thunk.of(exp.value)
    if isinstance(exp, Variable):
        thunk = env.lookup(exp.name)
        # An argument is evaluated at most once, even if it's an effectful constant.
        return thunk if thunk.memoize else Thunk(thunk.force)
    return Thunk(lambda: evaluate(exp, env))


def definition_thunk(definition: Definition, env: Environment) -> Thunk:
    if isinstance(definition, Constant):
        frame = Environment({}, env)
        bind_definitions(definition.sub_definitions, frame)
        return Thunk(lambda: evaluate(definition.expression, frame), memoize=not definition.effects)
    if isinstance(definition, CompoundFunction):
        return Thunk.of(Closure(definition.parameters, definition.body, definition.sub_definitions, env))
    if isinstance(definition, PrimitiveFunction):
        return Thunk.of(BuiltIn(definition))
    raise RuntimeError(f"Unknown definition: {definition}")


def bind_definitions(definitions: Dict[str, Definition], env: Environment) -> None:
    """Adds the definitions to the environment. They can refer to each other (and themselves)."""
    for name, definition in definitions.items():
        env.names[name] = definition_thunk(definition, env)


def global_environment(definitions: Dict[str, Definition]) -> Environment:
    env = Environment({})
    bind_definitions(definitions, env)
    return env


def equal(a: Value, b: Value) -> bool:
    if isinstance(a, StructValue) and isinstance(b, StructValue):
        return a.type_name == b.type_name and a.fields.keys() == b.fields.keys() \
            and all(equal(a.fields[k].force(), b.fields[k].force()) for k in a.fields)
    if isinstance(a, Function) or isinstance(b, Function):
        raise BehagolitError("Functions can not be compared.")
    return type(a) is type(b) and a == b


def to_python(value: Value) -> object:
    """Converts a value to plain Python data (structs become dicts with their fields evaluated)."""
    if isinstance(value, StructValue):
        return {name: to_python(thunk.force()) for name, thunk in value.fields.items()}
    return value
