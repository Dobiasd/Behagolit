"""Evaluates the definitions of a program, strictly: arguments are evaluated (from left to right) before a
function is called. Only guards and the lazy built-ins (`ifElse`, `&&`, `||`, `T.match`) evaluate just the parts they
need.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence as PySequence, Tuple, Union

from .errors import BehagolitError
from .syntax import Expression, Literal, Variable, Call, Lambda, Sequence, Let, Guard, Pattern, ConstructorPattern, \
    LiteralPattern, WILDCARD, Definition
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
        """Calls the closure, and then the closures it calls in tail position (see `TailCall`), in a loop. So a
        function that calls itself as the last thing it does (like `fold`) needs no stack."""
        closure, site = self, None
        try:
            while True:
                env = Environment(dict(zip(closure.params, args)), closure.env, closure.name)
                result: object = compiled(closure.body, True)(
                    with_definitions(closure.where, env) if closure.where else env)
                if not isinstance(result, TailCall):
                    return result  # type: ignore[return-value]
                closure, args = result.closure, result.args
                if result.env.in_program or site is None:
                    site = result
        except BehagolitError as e:
            # The call happened at the place of the last tail call in the program (its own frame is gone).
            if site is not None:
                locate(e, site.exp, site.env)
            raise


class TailCall:
    """A call of a closure in tail position: instead of calling it (and using a Python frame for it), it's returned to
    `Closure.call`, which calls it."""
    __slots__ = ("closure", "args", "exp", "env")

    def __init__(self, closure: Closure, args: List[Value], exp: Expression, env: Environment) -> None:
        self.closure, self.args, self.exp, self.env = closure, args, exp, env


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
    return compiled(exp)(env)


# An expression, turned into a Python function of the environment. Each expression is compiled once, when it's first
# evaluated, so the evaluation doesn't have to look at the kind of each expression again and again.
Code = Callable[[Environment], Value]


def compiled(exp: Expression, tail: bool = False) -> Code:
    """`tail`: the expression is the last thing the function evaluates (its value is the function's value), so a call
    of a closure there can be a `TailCall`."""
    key = "_tail_code" if tail else "_code"
    code: Optional[Code] = exp.__dict__.get(key)
    if code is None:
        code = compile_expression(exp, tail)
        object.__setattr__(exp, key, code)  # The expressions are frozen dataclasses.
    return code


def compile_expression(exp: Expression, tail: bool) -> Code:
    if isinstance(exp, Literal):
        literal = exp.value
        return lambda env: literal
    if isinstance(exp, Variable):
        return compile_variable(exp)
    if isinstance(exp, Call):
        return compile_call(exp, tail)
    if isinstance(exp, Lambda):
        params = [p.name for p in exp.params]
        body = exp.body
        return lambda env: Closure(params, body, {}, env)
    if isinstance(exp, Sequence):
        first, second = compiled(exp.first), compiled(exp.second, tail)

        def sequence(env: Environment) -> Value:
            first(env)
            return second(env)
        return sequence
    if isinstance(exp, Let):
        step_name, step_value, rest = exp.name, compiled(exp.value), compiled(exp.body, tail)
        return lambda env: rest(Environment({step_name: step_value(env)}, env))
    if isinstance(exp, Guard):
        return compile_guard(exp, tail)
    raise RuntimeError(f"Unknown expression {exp}.")


def compile_variable(exp: Variable) -> Code:
    name = exp.name

    def variable(env: Environment) -> Value:
        scope: Optional[Environment] = env
        while scope is not None:
            names = scope.names
            if name in names:
                found = names[name]
                if type(found) is Constant:
                    try:
                        return found.get()
                    except BehagolitError as e:  # from a constant, like `readLine`
                        locate(e, exp, env)
                        raise
                return found  # type: ignore[return-value]
            scope = scope.parent
        raise RuntimeError(f"Unknown name `{name}` at runtime.")
    return variable


def compile_call(exp: Call, tail: bool) -> Code:
    function = compiled(exp.function)
    args = [compiled(a) for a in exp.args]
    count = len(args)
    target = exp.function

    def call(env: Environment) -> Value:
        try:
            f = function(env)
            kind = type(f)
            if kind is Closure and f.arity == count:  # type: ignore[union-attr]
                if tail:
                    return TailCall(f, [a(env) for a in args], target, env)  # type: ignore[arg-type,return-value]
                return f.call([a(env) for a in args])  # type: ignore[union-attr]
            if kind is Primitive:
                assert isinstance(f, Primitive)
                if f.lazy:
                    if count >= f.arity:
                        result = f.impl(*[(lambda a=a: a(env)) for a in args[:f.arity]])
                        return apply(result, [a(env) for a in args[f.arity:]])
                elif count == f.arity:
                    return f.impl(*[a(env) for a in args])
            return apply(f, [a(env) for a in args])
        except BehagolitError as e:
            locate(e, target, env)
            raise
    return call


# Matches a value against a pattern. On success, it adds the names of the pattern to the dictionary.
Matcher = Callable[[Value, Dict[str, Union[Value, Constant]]], bool]


def matcher(pattern: ConstructorPattern) -> Matcher:
    constructor = pattern.constructor
    if all(isinstance(f, str) for f in pattern.fields):
        # The usual case: a constructor with names (or `_`) for its fields.
        names = [(i, f) for i, f in enumerate(pattern.fields) if isinstance(f, str) and f != WILDCARD]

        def flat(value: Value, found: Dict[str, Union[Value, Constant]]) -> bool:
            assert isinstance(value, Data)
            if value.constructor != constructor:
                return False
            for i, name in names:
                found[name] = value.fields[i]
            return True
        return flat
    parts: List[Tuple[int, Union[str, Matcher, LiteralPattern]]] = [
        (i, matcher(f) if isinstance(f, ConstructorPattern) else f)
        for i, f in enumerate(pattern.fields) if f != WILDCARD]

    def nested(value: Value, found: Dict[str, Union[Value, Constant]]) -> bool:
        assert isinstance(value, Data)
        if value.constructor != constructor:
            return False
        for i, part in parts:
            field = value.fields[i]
            if isinstance(part, str):
                found[part] = field
            elif isinstance(part, LiteralPattern):
                if field != part.value:
                    return False
            elif not part(field, found):
                return False
        return True
    return nested


def compile_guard(exp: Guard, tail: bool) -> Code:
    cases: List[Tuple[Optional[Code], Optional[Tuple[Code, Matcher]], Code]] = []
    for condition, value in exp.cases:
        if isinstance(condition, Pattern):
            pattern = (compiled(condition.subject), matcher(condition.pattern))
            cases.append((None, pattern, compiled(value, tail)))
        else:
            cases.append((compiled(condition), None, compiled(value, tail)))
    otherwise = compiled(exp.otherwise, tail)

    def guard(env: Environment) -> Value:
        for test, pattern, value in cases:
            if pattern is not None:
                subject_code, match = pattern
                names: Dict[str, Union[Value, Constant]] = {}
                if match(subject_code(env), names):
                    return value(Environment(names, env) if names else env)
            elif test(env):  # type: ignore[misc]
                return value(env)
        return otherwise(env)
    return guard


def locate(error: BehagolitError, exp: Expression, env: Environment) -> None:
    """The innermost function or constant of the program (not of the prelude) is where an error happened, for the
    author of the program."""
    if error.line is None and env.in_program and exp.position is not None:
        error.line, error.column = exp.position
        error.definition = env.definition
        error.file = env.file

