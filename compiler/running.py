from typing import Optional, Dict

from .augmenting import augment
from .built_ins import default_environment
from .expressions import Expression, Definition
from .interpreting import evaluate, definitions_to_expressions, interpret
from .lexing import lex
from .parsing import parse, parse_expression
from .ubiquefix import check_types, check_expression


def load(source: str) -> Dict[str, Definition]:
    """Parses and type checks a program, returning the resolved user definitions."""
    user_definitions, type_aliases = parse(lex(augment(source)))
    return check_types(user_definitions, type_aliases)


def run_source(source: str, expression: Optional[str] = None) -> Expression:
    """Evaluates `expression` (or `main`, if not given) in the context of the program `source`."""
    user_definitions, type_aliases = parse(lex(augment(source))) if source.strip() else ({}, {})
    resolved = check_types(user_definitions, type_aliases)
    if expression is None:
        return interpret(resolved)
    exp, _ = parse_expression(lex(augment(expression)))
    typed = check_expression(exp, user_definitions, type_aliases)
    env = definitions_to_expressions(default_environment() | resolved)
    return evaluate(env, typed.exp)
