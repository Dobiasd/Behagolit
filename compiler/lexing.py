"""Turns source code into tokens.

The layout (off-side rule) is handled here, too: every non-blank line ends with a `LineEnd`,
and indenting by 4 spaces opens a scope (`ScopeOpen`), dedenting closes it (`ScopeClose`).
"""

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from .errors import ParseException

INDENTATION = 4


@dataclass(frozen=True)
class Token:
    # The source position, only for error messages. It does not take part in comparisons.
    line: int = field(default=0, compare=False, repr=False, kw_only=True)
    column: int = field(default=0, compare=False, repr=False, kw_only=True)
    # The column after the token, so that error messages can show the source of an expression.
    end: int = field(default=0, compare=False, repr=False, kw_only=True)


@dataclass(frozen=True)
class Name(Token):
    value: str


@dataclass(frozen=True)
class StringConstant(Token):
    value: str


@dataclass(frozen=True)
class IntegerConstant(Token):
    value: int


@dataclass(frozen=True)
class BoolConstant(Token):
    value: bool


@dataclass(frozen=True)
class NoneConstant(Token):
    pass


@dataclass(frozen=True)
class LeftParenthesis(Token):
    pass


@dataclass(frozen=True)
class RightParenthesis(Token):
    pass


@dataclass(frozen=True)
class LeftBracket(Token):
    pass


@dataclass(frozen=True)
class RightBracket(Token):
    pass


@dataclass(frozen=True)
class Comma(Token):
    pass


@dataclass(frozen=True)
class Colon(Token):
    pass


@dataclass(frozen=True)
class Assignment(Token):
    pass


@dataclass(frozen=True)
class ColonEqual(Token):
    pass


@dataclass(frozen=True)
class Arrow(Token):
    pass


@dataclass(frozen=True)
class VerticalBar(Token):
    pass


@dataclass(frozen=True)
class Else(Token):
    """`else`, the last case of a guard: `| x < 0 -> "negative" | else -> "not negative"`."""


@dataclass(frozen=True)
class Is(Token):
    """`is`, in a case of a guard that tells the options of a type apart: `| xs is Node x rest -> x`."""


@dataclass(frozen=True)
class Bang(Token):
    """`!`, followed by the effects of a function, e.g. `(String -> None ! Output)`."""


@dataclass(frozen=True)
class Hole(Token):
    """A lone `_`, marking the position of the function name among its parameters."""


@dataclass(frozen=True)
class LineEnd(Token):
    """End of a line."""


@dataclass(frozen=True)
class Sequence(Token):
    """`;`: `a ; b` evaluates `a`, then `b`."""


@dataclass(frozen=True)
class LineStep(Sequence):
    """The end of a line in a block after `->`, which separates its steps like `;` (made by the parser).
    `block` is the position of that `->`. For everything else in the block (like a lambda on one of its lines), it's
    the end of the line, which ends a lambda or the `else` case of a guard."""
    block: Tuple[int, int] = (0, 0)


@dataclass(frozen=True)
class Backslash(Token):
    """`\\`, which starts a lambda: `\\x -> x * 2`."""


@dataclass(frozen=True)
class Pipe(Token):
    """`|>`: `x |> f a` is `f x a`."""


@dataclass(frozen=True)
class ScopeOpen(Token):
    pass


@dataclass(frozen=True)
class ScopeClose(Token):
    pass


TOKEN_PATTERN = re.compile(r"""
    (?P<space>\s+)
  | (?P<comment>\#.*)
  | (?P<string>"(?:[^"\\]|\\.)*")
  | (?P<integer>\d+(?:_\d+)*)
  | (?P<word>[A-Za-z_][A-Za-z0-9_.]*)
  | (?P<punctuation>:=|[()\[\],:;\\])
  | (?P<symbol>[-+*/%<>=!&|^~?@$]+)
""", re.VERBOSE)

OPERATOR_CHARACTERS = "-+*/%<>=!&|^~?@$"

# Reserved symbols. All other symbols are names of operators (like `+` or `++`), see `operator_precedence`.

SYMBOLS: Dict[str, Callable[..., Token]] = {
    "(": LeftParenthesis, ")": RightParenthesis, "[": LeftBracket, "]": RightBracket,
    ",": Comma, ":": Colon, "=": Assignment, ":=": ColonEqual, "!": Bang,
    "->": Arrow, "|": VerticalBar, ";": Sequence, "\\": Backslash, "|>": Pipe,
}

WORDS: Dict[str, Callable[..., Token]] = {
    "true": lambda **pos: BoolConstant(True, **pos),
    "false": lambda **pos: BoolConstant(False, **pos),
    "none": NoneConstant,
    "else": Else,
    "is": Is,
    "_": Hole,
}


ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


def unescape(text: str, line: int, column: int) -> str:
    """`\\n`, `\\t`, `\\\\` and `\\"` in a string literal."""
    def replace(match: re.Match[str]) -> str:
        escaped = match.group(1)
        if escaped not in ESCAPES:
            known = ", ".join(f"`\\{e}`" for e in ESCAPES)
            raise ParseException(f"Unknown escape sequence `\\{escaped}` in a string. Known ones: {known}.", line,
                                 column=column)
        return ESCAPES[escaped]

    return re.sub(r"\\(.)", replace, text)


def lex_line(text: str, line: int) -> List[Token]:
    tokens: List[Token] = []
    pos = 0
    while pos < len(text):
        match = TOKEN_PATTERN.match(text, pos)
        if match is None:
            raise ParseException(f"Unexpected character: {text[pos]}", line, column=pos + 1)
        position = {"line": line, "column": pos + 1, "end": match.end() + 1}
        pos = match.end()
        kind, lexeme = match.lastgroup, match.group()
        if kind == "string":
            tokens.append(StringConstant(unescape(lexeme[1:-1], line, position["column"]), **position))
        elif kind == "integer":
            tokens.append(IntegerConstant(int(lexeme), **position))
        elif kind == "word":
            make_word = WORDS.get(lexeme)
            tokens.append(Name(lexeme, **position) if make_word is None else make_word(**position))
        elif kind in ("punctuation", "symbol"):
            make_symbol = SYMBOLS.get(lexeme)
            tokens.append(Name(lexeme, **position) if make_symbol is None else make_symbol(**position))
    return tokens


def is_operator(name: str) -> bool:
    return all(c in OPERATOR_CHARACTERS for c in name)


def operator_precedence(name: str) -> Optional[int]:
    """Operators bind tighter the higher their level, which comes from their first character (like in Scala).
    Names that are not operators (like `map`) bind tighter than all operators."""
    if not is_operator(name):
        return None
    levels = {"|": 1, "&": 2, "=": 3, "!": 3, "<": 3, ">": 3, "+": 4, "-": 4, "*": 5, "/": 5, "%": 5}
    return levels.get(name[0], 6)


def indentation_level(text: str, line: int) -> int:
    if "\t" in text:
        raise ParseException("No tabs allowed.", line)
    spaces = len(text) - len(text.lstrip(" "))
    if spaces % INDENTATION != 0:
        raise ParseException(f"Indentation must be a multiple of {INDENTATION} spaces.", line)
    return spaces // INDENTATION


def lex(source: str) -> List[Token]:
    tokens: List[Token] = []
    level = 0
    for line, text in enumerate(source.split("\n"), start=1):
        line_tokens = lex_line(text, line)
        if not line_tokens:
            continue  # Blank lines and comments are ignored, so they do not end an indented block.
        new_level = indentation_level(text, line)
        if new_level > level:
            tokens += [ScopeOpen(line=line) for _ in range(new_level - level)]
        else:
            tokens += [ScopeClose(line=line) for _ in range(level - new_level)]
        level = new_level
        tokens += line_tokens
        tokens.append(LineEnd(line=line, column=len(text) + 1, end=len(text) + 1))
    tokens += [ScopeClose(line=len(source.split("\n"))) for _ in range(level)]
    return tokens
