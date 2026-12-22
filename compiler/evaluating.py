"""Evaluates the definitions of a program, strictly: arguments are evaluated (from left to right) before a
function is called. Only guards and the lazy built-ins (`ifElse`, `&&`, `||`, `T.match`) evaluate just the parts they
need.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence as PySequence, Union

from .errors import BehagolitError
from .syntax import Expression, Literal, Variable, Call, Lambda, Sequence, Let, Guard, Pattern, Definition
from .values import Data, Function, Primitive, Value, apply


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
                env = Environment({}, self.env, self.definition.name)
                value = evaluate(self.definition.body, with_definitions(self.definition.where, env))
        finally:
            self.evaluating = False
        if not self.definition.effects:
            self.value, self.has_value = value, True
        return value


class Environment:
    """The values of the names in scope. For error messages, it also knows the definition whose body is evaluated,
    and whether that's part of the program (not of the prelude)."""

    def __init__(self, names: Dict[str, Union[Value, Constant]], parent: Optional[Environment] = None,
                 definition: Optional[str] = None, in_program: Optional[bool] = None,
                 file: Optional[str] = None) -> None:
        self.names = names
        self.parent = parent
        # The file of the imported module that the definitions are from (`None` for the program that was run).
        self.file: Optional[str] = file or (parent.file if parent else None)
        self.definition: Optional[str] = definition or (parent.definition if parent else None)
        self.in_program: bool = in_program if in_program is not None else (parent.in_program if parent else False)

    def lookup(self, name: str) -> Value:
        env: Optional[Environment] = self
        while env is not None:
            if name in env.names:
                found = env.names[name]
                return found.get() if isinstance(found, Constant) else found
            env = env.parent
        raise RuntimeError(f"Unknown name `{name}` at runtime.")


class Closure(Function):
    def __init__(self, params: List[str], body: Expression, where: Dict[str, Definition], env: Environment,
                 name: Optional[str] = None) -> None:
        self.params = params
        self.arity = len(params)
        self.body = body
        self.where = where
        self.env = env
        self.name = name

    def call(self, args: PySequence[Value]) -> Value:
        env = Environment(dict(zip(self.params, args)), self.env, self.name)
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
    return Closure([p.name for p in definition.params], definition.body, definition.where, env, definition.name)


def evaluate(exp: Expression, env: Environment) -> Value:
    if isinstance(exp, Literal):
        return exp.value
    if isinstance(exp, Variable):
        try:
            return env.lookup(exp.name)
        except BehagolitError as e:  # from a constant, like `readLine`
            locate(e, exp, env)
            raise
    if isinstance(exp, Call):
        # (Not a function of its own: deep recursion in a program needs as few Python frames as possible.)
        try:
            function = evaluate(exp.function, env)
            if isinstance(function, Primitive) and function.lazy and len(exp.args) >= function.arity:
                lazy_args, rest = exp.args[:function.arity], exp.args[function.arity:]
                result = function.impl(*[(lambda a=a: evaluate(a, env)) for a in lazy_args])
                return apply(result, [evaluate(a, env) for a in rest])
            return apply(function, [evaluate(a, env) for a in exp.args])
        except BehagolitError as e:
            locate(e, exp.function, env)
            raise
    if isinstance(exp, Lambda):
        return Closure([p.name for p in exp.params], exp.body, {}, env)
    if isinstance(exp, Sequence):
        evaluate(exp.first, env)
        return evaluate(exp.second, env)
    if isinstance(exp, Let):
        return evaluate(exp.body, Environment({exp.name: evaluate(exp.value, env)}, env))
    if isinstance(exp, Guard):
        for condition, value in exp.cases:
            if isinstance(condition, Pattern):
                subject = evaluate(condition.subject, env)
                assert isinstance(subject, Data)
                if subject.constructor == condition.constructor:
                    names: Dict[str, Union[Value, Constant]] = dict(zip(condition.names, subject.fields))
                    return evaluate(value, Environment(names, env) if names else env)
            elif evaluate(condition, env):
                return evaluate(value, env)
        return evaluate(exp.otherwise, env)
    raise RuntimeError(f"Unknown expression {exp}.")


def locate(error: BehagolitError, exp: Expression, env: Environment) -> None:
    """The innermost function or constant of the program (not of the prelude) is where an error happened, for the
    author of the program."""
    if error.line is None and env.in_program and exp.position is not None:
        error.line, error.column = exp.position
        error.definition = env.definition
        error.file = env.file

