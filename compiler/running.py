from typing import Optional

from .built_ins import default_environment
from .errors import BehagolitError
from .expressions import Expression, Variable
from .interpreting import evaluate, global_environment, to_python
from .lexing import lex
from .parsing import parse, parse_expression
from .ubiquefix import check_types, check_expression


def run_source(source: str, expression: Optional[str] = None) -> object:
    """Evaluates `expression` (or `main`, if not given) in the context of the program `source`.
    Returns the result as plain Python data."""
    user_definitions, type_aliases = parse(lex(source))
    resolved = check_types(user_definitions, type_aliases)
    if expression is None:
        if "main" not in resolved:
            raise BehagolitError("The program has no `main`.")
        exp: Expression = Variable("main")
    else:
        exp = check_expression(parse_expression(lex(expression)), user_definitions, type_aliases).exp
    return to_python(evaluate(exp, global_environment(default_environment() | resolved)))
