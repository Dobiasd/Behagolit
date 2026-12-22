"""Evaluates the definitions of a program, strictly: arguments are evaluated (from left to right) before a
function is called. Only guards and the lazy built-ins (`ifElse`, `&&`, `||`, `T.match`) evaluate just the parts they
need.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence as PySequence, Union

from .errors import BehagolitError
from .syntax import Expression, Literal, Variable, Call, Lambda, Sequence, Let, Guard, Definition
from .values import Function, Primitive, Value, apply


class Constant:
    """A definition without parameters. It is evaluated when it's used for the first time. A pure constant keeps
    its value; one with effects is evaluated again at each use, so its effects happen each time."""

    def __init__(self, definition: Definition, env: Environment) -> None:
        self.definition = definition
        self.env = env
        self.has_value = False
        self.value: Value = None
        self.evaluating = False

    def get(self) -> Value:
        if self.has_value:
            return self.value
        if self.evaluating:
            raise BehagolitError(f"`{self.definition.name}` is defined in terms of itself.")
        self.evaluating = True
        value: Value
        try:
            if self.definition.impl is not None:
                value = self.definition.impl()
            else:
                assert self.definition.body is not None
                value = evaluate(self.definition.body, with_definitions(self.definition.where, self.env))
        finally:
            self.evaluating = False
        if not self.definition.effects:
            self.value, self.has_value = value, True
        return value


class Environment:
    def __init__(self, names: Dict[str, Union[Value, Constant]], parent: Optional[Environment] = None) -> None:
        self.names = names
        self.parent = parent

    def lookup(self, name: str) -> Value:
        env: Optional[Environment] = self
        while env is not None:
            if name in env.names:
                found = env.names[name]
                return found.get() if isinstance(found, Constant) else found
            env = env.parent
        raise RuntimeError(f"Unknown name `{name}` at runtime.")


class Closure(Function):
    def __init__(self, params: List[str], body: Expression, where: Dict[str, Definition], env: Environment) -> None:
        self.params = params
        self.arity = len(params)
        self.body = body
        self.where = where
        self.env = env

    def call(self, args: PySequence[Value]) -> Value:
        env = Environment(dict(zip(self.params, args)), self.env)
        return evaluate(self.body, with_definitions(self.where, env))


def with_definitions(definitions: Dict[str, Definition], parent: Environment) -> Environment:
    if not definitions:
        return parent
    env = Environment({}, parent)
    for name, definition in definitions.items():
        env.names[name] = value_of(definition, env)
    return env


def value_of(definition: Definition, env: Environment) -> Union[Value, Constant]:
    if not definition.params:
        return Constant(definition, env)
    if definition.impl is not None:
        return Primitive(definition.name, len(definition.params), definition.impl, definition.lazy)
    assert definition.body is not None
    return Closure([p.name for p in definition.params], definition.body, definition.where, env)


def evaluate(exp: Expression, env: Environment) -> Value:
    if isinstance(exp, Literal):
        return exp.value
    if isinstance(exp, Variable):
        return env.lookup(exp.name)
    if isinstance(exp, Call):
        function = evaluate(exp.function, env)
        if isinstance(function, Primitive) and function.lazy and len(exp.args) >= function.arity:
            lazy_args, rest = exp.args[:function.arity], exp.args[function.arity:]
            result = function.impl(*[(lambda a=a: evaluate(a, env)) for a in lazy_args])
            return apply(result, [evaluate(a, env) for a in rest])
        return apply(function, [evaluate(a, env) for a in exp.args])
    if isinstance(exp, Lambda):
        return Closure([p.name for p in exp.params], exp.body, {}, env)
    if isinstance(exp, Sequence):
        evaluate(exp.first, env)
        return evaluate(exp.second, env)
    if isinstance(exp, Let):
        return evaluate(exp.body, Environment({exp.name: evaluate(exp.value, env)}, env))
    if isinstance(exp, Guard):
        for condition, value in exp.cases:
            if evaluate(condition, env):
                return evaluate(value, env)
        return evaluate(exp.otherwise, env)
    raise RuntimeError(f"Unknown expression {exp}.")
