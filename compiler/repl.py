"""An interactive session: `python3 -m compiler`, or `python3 -m compiler -i file.bhg` to start with the definitions
of a file. Expressions are evaluated and shown with their types, `name = value` keeps a value, and definitions
(`name:Type ... = body`) are added to the session. See `HELP`.
"""

import sys
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, TextIO, Tuple

from . import built_ins
from .checking import Entry, Environment as TypeEnvironment, infer_expression
from .errors import BehagolitError, ParseException
from .evaluating import Environment, evaluate
from .lexing import lex, Token, Name, Colon, ColonEqual, LeftBracket, RightBracket, Assignment, LineEnd, ScopeOpen, \
    ScopeClose
from .parsing import Scope, ExpressionParser, check_parameter_name
from .running import IMPORT, Program, load_program, environment, with_big_stack
from .syntax import Expression, VALUE, describe, type_to_str, effects_to_str
from .values import Value, show

HELP = """\
Type an expression to see its value and its type, e.g. `1 upTo 4 map (* 2) sum`.
  name = expression       keeps the value, for the following lines
  import name             imports the module name.bhg
  name:Type ... = body    adds a definition (or replaces the one with the same name),
                          also a type definition like `Point := Point x:Integer y:Integer`.
                          After a line that ends with `=`, `:=`, `(`, `[`, `,` or `->`, more lines follow, until an
                          empty line.
  :t expression           shows only the type
  :p expression           shows how the expression is parsed, e.g. `(+ 1 (* 2 3))` for `1 + 2 * 3`
  :defs                   shows the definitions of the session
  :q                      quits (as does the end of the input)"""

CONTINUATION_ENDINGS = ("=", ":=", "(", "[", ",", "->")


def chunks(source: str) -> List[str]:
    """The top-level definitions of a source, each with its indented lines. Blank lines and comments stay with the
    definition before them (or the first one), so that the chunks together are the source, with the same lines."""
    result: List[List[str]] = []
    pending: List[str] = []
    for line in source.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or (line[0] == " " and result):
            (result[-1] if result else pending).append(line)
        else:
            result.append(pending + [line])
            pending = []
    return ["\n".join(lines) for lines in result]


def layout_free(tokens: List[Token]) -> List[Token]:
    """An expression typed over several lines is one expression."""
    return [t for t in tokens if not isinstance(t, (LineEnd, ScopeOpen, ScopeClose))]


def defined_name(chunk: str) -> Optional[str]:
    """The name a definition defines, if the text is one: `name:...` or `Type := ...` or `Type[a] := ...`.
    `import name` counts as a definition (of itself)."""
    first = next((line for line in chunk.split("\n") if line.strip() and not line.strip().startswith("#")), "")
    if IMPORT.match(first):
        return first.strip()
    tokens = layout_free(lex(chunk))
    if len(tokens) < 2 or not isinstance(tokens[0], Name):
        return None
    if isinstance(tokens[1], (Colon, ColonEqual)):
        return tokens[0].value
    if isinstance(tokens[1], LeftBracket):
        closing = next((i for i, t in enumerate(tokens) if isinstance(t, RightBracket)), None)
        if closing is not None and closing + 1 < len(tokens) and isinstance(tokens[closing + 1], ColonEqual):
            return tokens[0].value
    return None


class Session:
    def __init__(self, source: str = "", directory: Optional[Path] = None) -> None:
        # Where the modules are that the session imports.
        self.directory = directory
        self.definitions: Dict[str, str] = {}
        for chunk in chunks(source):
            name = defined_name(chunk)
            if name is None:
                raise BehagolitError(f"Not a definition: {chunk.splitlines()[0]}")
            self.definitions[name] = chunk
        self.program: Program = load_program(self.source(), directory)
        # The values kept with `name = expression`.
        self.values: Dict[str, Tuple[Value, Entry]] = {}

    def source(self) -> str:
        return "\n".join(self.definitions.values())

    def define(self, chunk: str, name: str) -> None:
        definitions = dict(self.definitions)
        definitions[name] = chunk
        try:
            program = load_program("\n".join(definitions.values()), self.directory)
        except BehagolitError as e:
            # Lines are counted from the start of the new definition, if the error is in it.
            names = list(definitions)
            offset = sum(definitions[n].count("\n") + 1 for n in names[:names.index(name)])
            if e.line is not None and offset < e.line <= offset + chunk.count("\n") + 1:
                e.line -= offset
            raise
        self.definitions, self.program = definitions, program
        self.values.pop(name, None)

    def parse(self, text: str) -> Expression:
        return self.parse_tokens(layout_free(lex(text)), text)

    def parse_tokens(self, tokens: List[Token], text: str) -> Expression:
        parser = ExpressionParser(tokens, text.split("\n"))
        expression = parser.full_expression(Scope({name: VALUE for name in self.values}, self.program.scope))
        parser.finish()
        return expression

    def infer(self, exp: Expression) -> Tuple[Entry, frozenset[str]]:
        env = TypeEnvironment({name: entry for name, (_, entry) in self.values.items()}, self.program.type_env)
        return infer_expression(exp, self.program.types, env)

    def evaluate(self, exp: Expression) -> Value:
        env = Environment({name: value for name, (value, _) in self.values.items()}, environment(self.program))
        return with_big_stack(lambda: evaluate(exp, env))

    def handle(self, text: str) -> str:
        """The answer to an input: a value with its type, or a message."""
        stripped = text.strip()
        if stripped in (":h", ":help"):
            return HELP
        if stripped == ":defs":
            return self.source() or "(no definitions)"
        if stripped.startswith(":t "):
            entry, effects = self.infer(self.parse(stripped[3:]))
            return type_to_str(entry.type) + effects_to_str(effects)
        if stripped.startswith(":p "):
            return describe(self.parse(stripped[3:]))
        if stripped.startswith(":"):
            return f"Unknown command `{stripped.split()[0]}`. Type :h for help."
        name = defined_name(text)
        if name is not None:
            self.define(text, name)
            return f"imported `{name[len('import'):].strip()}`" if IMPORT.match(name) else f"defined `{name}`"
        tokens = layout_free(lex(stripped))
        if len(tokens) >= 2 and isinstance(tokens[0], Name) and isinstance(tokens[1], Assignment):
            name_token = tokens[0]
            check_parameter_name(name_token.value, lambda message: ParseException(
                message, position=(name_token.line, name_token.column)), kind="Names of values")
            if len(tokens) == 2:
                raise BehagolitError(f"Expected a value for `{name_token.value}` after `=`.")
            value_expression = self.parse_tokens(tokens[2:], stripped)
            entry, effects = self.infer(value_expression)
            value = self.evaluate(value_expression)
            self.values[name_token.value] = (value, entry)
            return f"{name_token.value} = {show(value)} : {type_to_str(entry.type)}"
        exp = self.parse(stripped)
        entry, effects = self.infer(exp)
        value = self.evaluate(exp)
        if value is None and type_to_str(entry.type) == "None":
            return ""  # e.g. after `printLine "a"`
        return f"{show(value)} : {type_to_str(entry.type)}{effects_to_str(effects)}"


def inputs(read: Callable[[str], Optional[str]]) -> Iterator[str]:
    """The inputs, each one line, or several lines for a definition that goes on."""
    while True:
        line = read("> ")
        if line is None:
            return
        if not line.strip() or line.strip().startswith("#"):
            continue
        lines = [line]
        if line.rstrip().endswith(CONTINUATION_ENDINGS):
            while True:
                more = read("... ")
                if more is None or not more.strip():
                    break
                lines.append(more)
        yield "\n".join(lines)


def repl(stdin: TextIO, stdout: TextIO, source: str = "", interactive: bool = False,
         directory: Optional[Path] = None) -> None:
    def read(prompt: str) -> Optional[str]:
        if interactive:
            try:
                return input(prompt)
            except EOFError:
                stdout.write("\n")
                return None
        line = stdin.readline()
        return line.removesuffix("\n") if line else None

    built_ins.io = built_ins.IO(stdin, stdout)
    try:
        session = Session(source, directory)
        if interactive:
            stdout.write("Behagolit. Type :h for help.\n")
        for text in inputs(read):
            if text.strip() in (":q", ":quit"):
                break
            try:
                answer = session.handle(text)
            except BehagolitError as e:
                answer = f"error: {e}"
            if answer:
                stdout.write(answer + "\n")
            stdout.flush()
    except BehagolitError as e:
        stdout.write(f"error: {e}\n")
    finally:
        built_ins.io = built_ins.IO(sys.stdin, sys.stdout)


def main(path: Optional[str]) -> None:
    source = ""
    if path is not None:
        with open(path, encoding="utf-8") as file:
            source = file.read()
    interactive = sys.stdin.isatty()
    if interactive:
        try:
            import readline  # noqa: F401  (line editing and history for `input`)
        except ImportError:
            pass
    repl(sys.stdin, sys.stdout, source, interactive, Path(path).parent if path is not None else None)
