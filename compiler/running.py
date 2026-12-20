from typing import Optional

from .built_ins import default_environment
from .errors import BehagolitError
from .expressions import Expression, Variable
from .interpreting import evaluate, definitions_to_expressions
from .lexing import lex
from .parsing import parse, parse_expression
from .ubiquefix import check_types, check_expression


def run_source(source: str, expression: Optional[str] = None) -> Expression:
    """Evaluates `expression` (or `main`, if not given) in the context of the program `source`."""
    user_definitions, type_aliases = parse(lex(source))
    resolved = check_types(user_definitions, type_aliases)
    if expression is None:
        if "main" not in resolved:
            raise BehagolitError("The program has no `main`.")
        exp: Expression = Variable("main")
    else:
        exp = check_expression(parse_expression(lex(expression)), user_definitions, type_aliases).exp
    return evaluate(definitions_to_expressions(default_environment() | resolved), exp)
