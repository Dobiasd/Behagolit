from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional, Tuple

from .built_ins import default_environment
from .errors import BehagolitError
from .expressions import Definition, Expression, Variable
from .interpreting import Environment, bind_definitions, evaluate, global_environment, to_python
from .lexing import lex
from .parsing import parse, parse_expression
from .type_checking import TypeDefinitions
from .ubiquefix import check_types, check_expression

PRELUDE_PATH = Path(__file__).parent / "prelude.bhg"


@lru_cache(maxsize=1)
def prelude() -> Tuple[Dict[str, Definition], TypeDefinitions]:
    """The resolved definitions and the types of the standard library."""
    definitions, types = parse(lex(PRELUDE_PATH.read_text(encoding="utf-8")))
    try:
        return check_types(definitions, types), types
    except BehagolitError as e:
        raise RuntimeError(f"Error in the prelude: {e}") from e


def load(source: str) -> Tuple[Dict[str, Definition], Dict[str, Definition], TypeDefinitions]:
    """Parses and type checks a program. Returns its resolved definitions,
    the prelude definitions it can use, and all type definitions."""
    prelude_definitions, prelude_types = prelude()
    user_definitions, user_types = parse(lex(source), prelude_types)
    for name in user_types.keys() & prelude_types.keys():
        raise BehagolitError(f"The type `{name}` is already defined in the prelude.")
    types = prelude_types | user_types
    return check_types(user_definitions, types, prelude_definitions), prelude_definitions, types


def run_source(source: str, expression: Optional[str] = None) -> object:
    """Evaluates `expression` (or `main`, if not given) in the context of the program `source`.
    Returns the result as plain Python data."""
    resolved, prelude_definitions, types = load(source)
    if expression is None:
        if "main" not in resolved:
            raise BehagolitError("The program has no `main`.")
        exp: Expression = Variable("main")
    else:
        exp = check_expression(parse_expression(lex(expression)), resolved, types, prelude_definitions).exp
    # The prelude has its own environment, so a program's definitions do not change what the prelude uses.
    env = Environment({}, global_environment(default_environment() | prelude_definitions))
    bind_definitions(resolved, env)
    return to_python(evaluate(exp, env))
