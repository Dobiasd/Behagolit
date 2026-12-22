"""Runs a program: lexing, parsing, type checking, evaluation."""

import io as python_io
import sys
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, Iterable, Iterator, Optional, TextIO, TypeVar

from . import built_ins
from .data_types import type_definitions
from .checking import Environment as TypeEnvironment, Entry, check_program, check_expression, entries
from .errors import BehagolitError
from .evaluating import Environment, with_definitions, evaluate
from .lexing import lex
from .parsing import Scope, parse, parse_expression, shape_of
from .syntax import Definition, Expression, TypeDefinitions, describe, effects_to_str
from .values import Value

PRELUDE_PATH = Path(__file__).parent / "prelude.bhg"

R = TypeVar("R")


@dataclass
class Program:
    definitions: Dict[str, Definition]
    types: TypeDefinitions
    scope: Scope
    type_env: TypeEnvironment
    prelude_definitions: Dict[str, Definition]


@lru_cache(maxsize=1)
def built_in_definitions() -> Dict[str, Definition]:
    return built_ins.built_ins()


@lru_cache(maxsize=1)
def prelude() -> Program:
    """The parsed and checked standard library."""
    definitions = built_in_definitions()
    scope = Scope(shape_of(definitions))
    type_env = TypeEnvironment(entries(definitions, frozenset()))
    return load(PRELUDE_PATH.read_text(encoding="utf-8"), scope, type_env, {}, {})


def all_definitions(definitions: Iterable[Definition]) -> Iterator[Definition]:
    """The definitions, and their sub-definitions."""
    for definition in definitions:
        yield definition
        yield from all_definitions(definition.where.values())


def load(source: str, scope: Scope, type_env: TypeEnvironment, known_types: TypeDefinitions,
         prelude_definitions: Dict[str, Definition]) -> Program:
    definitions, types = parse(source, lex(source), scope)
    for name in types.keys() & known_types.keys():
        raise BehagolitError(f"The type `{name}` is already defined in the prelude.", types[name].line)
    # Other names of the prelude can be defined again, but not the ones that come with its types.
    # (Also not in sub-definitions: list literals like `[1]` use `Node` and `Empty`.)
    nested = {d.name: d for d in all_definitions(definitions.values())}
    for known in known_types.values():
        for name in type_definitions(known).keys() & nested.keys():
            line = nested[name].line or next(
                (t.line for t in types.values() if name in type_definitions(t)), None)
            raise BehagolitError(f"`{name}` comes with the type `{known.name}` of the prelude, "
                                 f"so it can't be defined again.", line)
    all_types = known_types | types
    checked = check_program(definitions, all_types, type_env)
    return Program(definitions, all_types, Scope(shape_of(definitions), scope), checked, prelude_definitions)


def load_program(source: str) -> Program:
    """Parses and type checks a program, which can use the prelude."""
    base = prelude()
    return load(source, base.scope, base.type_env, base.types, base.definitions)


def environment(program: Program) -> Environment:
    # The prelude has its own environment, so a program's definitions do not change what the prelude uses.
    prelude_env = with_definitions(program.prelude_definitions,
                                   with_definitions(built_in_definitions(), Environment({})))
    return with_definitions(program.definitions, Environment({}, prelude_env, in_program=True))


def with_big_stack(function: Callable[[], R]) -> R:
    """The interpreter is recursive, so deep recursion in a program needs a big Python stack."""
    result: list[R] = []
    error: list[BaseException] = []

    def run() -> None:
        try:
            result.append(function())
        except BaseException as e:
            error.append(e)

    old_limit = sys.getrecursionlimit()
    sys.setrecursionlimit(1_000_000)
    threading.stack_size(512 * 1024 * 1024)
    try:
        thread = threading.Thread(target=run)
        thread.start()
        thread.join()
    finally:
        threading.stack_size(0)
        sys.setrecursionlimit(old_limit)
    if error:
        if isinstance(error[0], RecursionError):
            raise BehagolitError("The recursion is too deep.")
        raise error[0]
    return result[0]


def run_source(source: str, stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None) -> None:
    """Runs the `main` of a program."""
    program = load_program(source)
    if "main" not in program.definitions:
        raise BehagolitError("The program has no `main`.")
    built_ins.io = built_ins.IO(stdin or sys.stdin, stdout or sys.stdout)
    try:
        with_big_stack(lambda: environment(program).lookup("main"))
    finally:
        built_ins.io = built_ins.IO(sys.stdin, sys.stdout)


def run_to_string(source: str, stdin: str = "") -> str:
    """Runs a program with the given input and returns its output."""
    output = python_io.StringIO()
    run_source(source, python_io.StringIO(stdin), output)
    return output.getvalue()


def parse_in(source: str, expression: str) -> Expression:
    """Parses an expression that can use the names of a program."""
    return parse_expression(expression, load_program(source).scope)


def describe_in(source: str, expression: str) -> str:
    """Shows how an expression is parsed, e.g., `(+ 1 (* 2 3))` for `1 + 2 * 3`."""
    return describe(parse_in(source, expression))


def type_in(source: str, expression: str) -> str:
    """The type (and the effects) of an expression in a program."""
    program = load_program(source)
    t, effects = check_expression(parse_expression(expression, program.scope), program.types, program.type_env)
    return t + effects_to_str(effects)


def evaluate_in(source: str, expression: str) -> Value:
    program = load_program(source)
    exp = parse_expression(expression, program.scope)
    check_expression(exp, program.types, program.type_env)
    return with_big_stack(lambda: evaluate(exp, environment(program)))


__all__ = ["run_source", "run_to_string", "describe_in", "type_in", "evaluate_in", "Entry"]
