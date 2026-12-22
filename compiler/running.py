"""Runs a program: lexing, parsing, type checking, evaluation."""

import io as python_io
import os
import re
import sys
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, Iterable, Iterator, List, Optional, TextIO, Tuple, TypeVar, Union

from . import built_ins
from .data_types import type_definitions
from .checking import Environment as TypeEnvironment, Entry, check_program, check_expression, entries
from .errors import BehagolitError
from .evaluating import Constant, Environment, with_definitions, evaluate
from .lexing import lex
from .parsing import Scope, parse, parse_expression, shape_of
from .syntax import Definition, Expression, TypeDefinition, TypeDefinitions, Shape, describe, effects_to_str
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
    # The modules it imports (`import name`), with their file names.
    imports: List[Tuple[str, "Program"]] = field(default_factory=list)
    # The names of its own definitions in `type_env`, with their types.
    own_entries: Dict[str, Entry] = field(default_factory=dict)
    # Its own types (`types` also has the ones of the prelude and of the modules it imports).
    own_types: TypeDefinitions = field(default_factory=dict)
    # The types of the modules it imports, also indirectly, with the files that define them. Each type name is defined
    # once among them, so a name always means the same type.
    module_types: Dict[str, Tuple[TypeDefinition, str]] = field(default_factory=dict)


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
        where = "the prelude" if name in prelude_types() else "an imported module"
        raise BehagolitError(f"The type `{name}` is already defined in {where}.", types[name].line)
    # Other names of the prelude can be defined again, but not the ones that come with its types.
    # (Also not in sub-definitions: list literals like `[1]` use `Node` and `Empty`.)
    nested = {d.name: d for d in all_definitions(definitions.values())}
    for known in known_types.values():
        for name in type_definitions(known).keys() & nested.keys():
            line = nested[name].line or next(
                (t.line for t in types.values() if name in type_definitions(t)), None)
            where = "of the prelude" if known.name in prelude_types() else "of an imported module"
            raise BehagolitError(f"`{name}` comes with the type `{known.name}` {where}, "
                                 f"so it can't be defined again.", line)
    all_types = known_types | types
    checked = check_program(definitions, all_types, type_env, types)
    return Program(definitions, all_types, Scope(shape_of(definitions), scope), checked, prelude_definitions,
                   own_entries=dict(checked.names), own_types=types)


def prelude_types() -> TypeDefinitions:
    return prelude().types


IMPORT = re.compile(r"import[ \t]+([a-z][A-Za-z0-9_]*(?:\.[a-z][A-Za-z0-9_]*)*)[ \t]*(#.*)?$")


def imports_of(source: str) -> Tuple[str, List[Tuple[str, int]]]:
    """The lines `import name` (at the start of a line, anywhere in the file), and the source without them (as empty
    lines, so the line numbers stay the same). `import shapes.circle` is the file `shapes/circle.bhg`."""
    lines = source.split("\n")
    names: List[Tuple[str, int]] = []
    for index, line in enumerate(lines):
        if line.startswith("import ") or line.startswith("import\t") or line == "import":
            match = IMPORT.match(line)
            if match is None:
                raise BehagolitError("Expected the name of a module after `import`, like `import geometry` (for "
                                     "the file geometry.bhg).", index + 1)
            names.append((match.group(1), index + 1))
            lines[index] = ""
    return "\n".join(lines), names


class Modules:
    """The modules loaded for one program, by their paths, so each is loaded once."""

    def __init__(self) -> None:
        self.loaded: Dict[Path, Tuple[str, Program]] = {}
        self.loading: List[Path] = []

    def load(self, name: str, directory: Path, line: int) -> Tuple[str, Program]:
        path = (directory / Path(*name.split("."))).with_suffix(".bhg").resolve()
        if path in self.loaded:
            return self.loaded[path]
        label = os.path.relpath(path)
        if path in self.loading:
            cycle = " -> ".join(os.path.relpath(p) for p in self.loading[self.loading.index(path):] + [path])
            raise BehagolitError(f"The modules import each other: {cycle}.", line)
        if not path.is_file():
            raise BehagolitError(f"There is no module `{name}` (the file {label}).", line)
        self.loading.append(path)
        try:
            program = load_with_imports(path.read_text(encoding="utf-8"), path.parent, self)
        except BehagolitError as e:
            if e.file is None:
                e.file = label
            raise
        finally:
            self.loading.pop()
        self.loaded[path] = (label, program)
        return label, program


def load_with_imports(source: str, directory: Path, modules: Modules) -> Program:
    """Parses and type checks a program (or a module), which can use the prelude and the modules it imports.
    The names of a module are its top-level definitions and types (not the ones of the modules it imports)."""
    base = prelude()
    source, names = imports_of(source)
    imported = [modules.load(name, directory, line) for name, line in names]
    shapes: Dict[str, Shape] = {}
    entries_: Dict[str, Entry] = {}
    types: TypeDefinitions = dict(base.types)
    origin: Dict[str, str] = {}
    module_types: Dict[str, Tuple[TypeDefinition, str]] = {}
    for (label, module), (_, line) in zip(imported, names):
        reached = dict(module.module_types)
        reached.update((name, (td, label)) for name, td in module.own_types.items())
        for name, (td, file) in reached.items():
            if name in module_types and module_types[name][0] is not td:
                raise BehagolitError(f"The type `{name}` is defined in both {module_types[name][1]} and {file}.", line)
            module_types[name] = (td, file)
        for name, definition in module.definitions.items():
            if name in origin and origin[name] != label:
                raise BehagolitError(f"`{name}` is defined in both {origin[name]} and {label}.", line)
            origin[name] = label
            shapes[name] = definition.shape
            entries_[name] = module.own_entries[name]
        types.update(module.own_types)
    scope = Scope(shapes, base.scope) if shapes else base.scope
    type_env = TypeEnvironment(entries_, base.type_env) if entries_ else base.type_env
    program = load(source, scope, type_env, types, base.definitions)
    for name, definition in program.definitions.items():
        if name in origin:
            raise BehagolitError(f"`{name}` is already defined in {origin[name]}.", definition.line)
    for name, td in program.own_types.items():
        if name in module_types:
            raise BehagolitError(f"The type `{name}` is already defined in {module_types[name][1]}.", td.line)
    program.imports = imported
    program.module_types = module_types
    return program


def load_program(source: str, directory: Optional[Path] = None) -> Program:
    """Parses and type checks a program, which can use the prelude, and import modules from `directory` (by default,
    the current one)."""
    return load_with_imports(source, directory or Path.cwd(), Modules())


def environment(program: Program) -> Environment:
    # The prelude has its own environment, so a program's definitions do not change what the prelude uses.
    prelude_env = with_definitions(program.prelude_definitions,
                                   with_definitions(built_in_definitions(), Environment({})))
    return module_environment(program, prelude_env, None, {})


def module_environment(program: Program, prelude_env: Environment, file: Optional[str],
                       done: Dict[int, Environment]) -> Environment:
    """The environment of a program or module: the names it imports, then its own definitions. Each module is
    evaluated once (in its own environment), even if several modules import it."""
    if id(program) in done:
        return done[id(program)]
    imported: Dict[str, Union[Value, Constant]] = {}
    for label, module in program.imports:
        module_env = module_environment(module, prelude_env, label, done)
        for name in module.definitions:
            imported[name] = module_env.names[name]
    parent = Environment(imported, prelude_env, in_program=True, file=file)
    env = with_definitions(program.definitions, parent)
    if env is parent:
        env = Environment({}, parent)
    done[id(program)] = env
    return env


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


def run_source(source: str, stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None,
               directory: Optional[Path] = None) -> None:
    """Runs the `main` of a program. Its imports are relative to `directory` (by default, the current one)."""
    program = load_program(source, directory)
    if "main" not in program.definitions:
        raise BehagolitError("The program has no `main`.")
    built_ins.io = built_ins.IO(stdin or sys.stdin, stdout or sys.stdout)
    try:
        with_big_stack(lambda: environment(program).lookup("main"))
    finally:
        built_ins.io = built_ins.IO(sys.stdin, sys.stdout)


def run_to_string(source: str, stdin: str = "", directory: Optional[Path] = None) -> str:
    """Runs a program with the given input and returns its output."""
    output = python_io.StringIO()
    run_source(source, python_io.StringIO(stdin), output, directory)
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
