"""Runs the test files in `tests/`:

- `programs/*.bhg`: programs whose output must be the `.out` file next to them (with the `.in` file as input).
- `resolution.txt`: how expressions are parsed (`expression  =>  fully parenthesized form`).
- `types.txt`: the types of expressions (`expression  =>  Type ! Effects`).
- `errors.txt`: programs that must fail with the given error.
- `session/`: an interactive session.

In `resolution.txt` and `types.txt`, the definitions above the `===` line can be used in the expressions.
`=>  error: message` expects an error.
"""

import io
import os
import unittest
from pathlib import Path
from typing import Callable, Iterator, List, Tuple

from .errors import BehagolitError
from .repl import repl
from .running import describe_in, type_in, run_to_string, run_source, load_program

TESTS = Path(__file__).parent.parent / "tests"
EXAMPLES = Path(__file__).parent.parent / "examples"


def expression_cases(path: Path) -> Tuple[str, List[Tuple[int, str, str]]]:
    """The definitions and the `(line, expression, expected)` cases of a file."""
    text = path.read_text(encoding="utf-8")
    definitions, cases = text.split("\n===\n")
    result = []
    offset = definitions.count("\n") + 2
    for number, line in enumerate(cases.split("\n"), start=offset + 1):
        if line.strip() and not line.startswith("#"):
            expression, expected = line.split("  =>  ")
            result.append((number, expression.strip(), expected.strip()))
    return definitions, result


def error_cases(path: Path) -> Iterator[Tuple[str, str, str, str]]:
    """`### name`, the program, and `--> expected error`, with an optional `<-- input`."""
    for block in path.read_text(encoding="utf-8").split("### ")[1:]:
        name, rest = block.split("\n", 1)
        program, expected = rest.split("--> ")
        stdin = ""
        if "<-- " in program:
            program, stdin = program.split("<-- ")
        yield name.strip(), program, expected.strip(), stdin.replace("\\n", "\n").strip("\n")


def result_or_error(function: Callable[[], str]) -> str:
    try:
        return function()
    except BehagolitError as e:
        return f"error: {e}"


class TestBehagolit(unittest.TestCase):
    def check_expressions(self, file: str, function: Callable[[str, str], str]) -> None:
        definitions, cases = expression_cases(TESTS / file)
        load_program(definitions)  # The definitions themselves must be fine.
        for line, expression, expected in cases:
            with self.subTest(f"{file}:{line}: {expression}"):
                self.assertEqual(expected, result_or_error(lambda: function(definitions, expression)))

    def test_resolution(self) -> None:
        self.check_expressions("resolution.txt", describe_in)

    def test_types(self) -> None:
        self.check_expressions("types.txt", type_in)

    def test_errors(self) -> None:
        for name, program, expected, stdin in error_cases(TESTS / "errors.txt"):
            with self.subTest(name):
                self.assertEqual(expected, result_or_error(lambda: run_to_string(program, stdin)))

    def test_programs(self) -> None:
        # The programs (not the modules they import) have their expected output next to them.
        paths = [p for p in sorted((TESTS / "programs").glob("*.bhg")) + sorted(EXAMPLES.rglob("*.bhg"))
                 if p.with_suffix(".out").exists()]
        self.assertGreater(len(paths), 0)
        for path in paths:
            with self.subTest(str(path.relative_to(path.parent.parent))):
                stdin = path.with_suffix(".in")
                expected = path.with_suffix(".out").read_text(encoding="utf-8")
                output = run_to_string(path.read_text(encoding="utf-8"),
                                       stdin.read_text(encoding="utf-8") if stdin.exists() else "", path.parent)
                self.assertEqual(expected, output)

    def test_modules(self) -> None:
        """Programs that import modules, with their output or error. (Paths in errors are relative to the current
        directory, which is the root of the repository.)"""
        paths = [p for p in sorted((TESTS / "modules").glob("*.bhg")) if p.with_suffix(".out").exists()]
        self.assertGreater(len(paths), 0)
        cwd = Path.cwd()
        os.chdir(TESTS.parent)
        try:
            for path in paths:
                with self.subTest(path.name):
                    expected = path.with_suffix(".out").read_text(encoding="utf-8")
                    output = result_or_error(lambda: run_to_string(path.read_text(encoding="utf-8"), "", path.parent))
                    self.assertEqual(expected.rstrip("\n"), output.rstrip("\n"))
        finally:
            os.chdir(cwd)

    def test_session(self) -> None:
        """An interactive session, with the input `session/session.in`."""
        output = io.StringIO()
        stdin = io.StringIO((TESTS / "session" / "session.in").read_text(encoding="utf-8"))
        repl(stdin, output, (TESTS / "session" / "session.bhg").read_text(encoding="utf-8"))
        self.assertEqual((TESTS / "session" / "session.out").read_text(encoding="utf-8"), output.getvalue())

    def test_runs_with_real_stdout(self) -> None:
        output = io.StringIO()
        run_source('main:None ! Output = printLine "hi"', io.StringIO(), output)
        self.assertEqual("hi\n", output.getvalue())


if __name__ == "__main__":
    unittest.main()
