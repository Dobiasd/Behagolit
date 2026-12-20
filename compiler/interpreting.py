from functools import partial
from typing import Dict, List, Optional

from .built_ins import default_environment
from .expressions import PrimitiveClosure, Expression, Call, PrimitiveExpression, Variable, CompoundClosure, \
    CompoundFunction, PrimitiveFunction, Constant, Definition, ConstantClosure, PartialCall, PartialClosure, \
    Juxtaposition, Parenthesized, Section


def extend_env(environment: Dict[str, Expression],
               parameters: List[str],
               args: List[Expression]) -> Dict[str, Expression]:
    return environment | dict(zip(parameters, args))


def apply(closure: Expression, arguments: List[Expression]) -> Expression:
    if isinstance(closure, PartialClosure):
        remaining = iter(arguments)
        filled = [next(remaining) if operand is None else operand for operand in closure.operands]
        return apply(closure.function, filled)
    if isinstance(closure, PrimitiveClosure):
        return closure.impl(*list(map(partial(evaluate, closure.environment), arguments)))
    if isinstance(closure, CompoundClosure):
        extended_env = extend_env(closure.environment, closure.parameters, arguments)
        return evaluate(extended_env, closure.body)
    raise RuntimeError(f"Unknown closure type to apply: {closure}")


def evaluate(environment: Dict[str, Expression], exp: Expression) -> Expression:
    if isinstance(exp, (PrimitiveExpression, PartialClosure)):
        return exp
    if isinstance(exp, PrimitiveClosure):
        return PrimitiveClosure(exp.parameters, environment | exp.environment, exp.impl)
    if isinstance(exp, CompoundClosure):
        return CompoundClosure(exp.parameters, environment | exp.environment, exp.body)
    if isinstance(exp, Variable):
        return evaluate(environment, environment[exp.name])
    if isinstance(exp, ConstantClosure):
        return evaluate(environment | exp.environment, exp.body)
    if isinstance(exp, CompoundFunction):
        return CompoundClosure(exp.parameters, environment, exp.body)
    if isinstance(exp, PrimitiveFunction):
        return PrimitiveClosure(exp.parameters, environment, exp.impl)
    if isinstance(exp, Call):
        if isinstance(exp.operator, Variable) and exp.operator.name == "ifElse":
            cond = evaluate(environment, exp.operands[0])
            assert len(exp.operands) == 3 and isinstance(cond, PrimitiveExpression) and isinstance(cond.value, bool)
            return evaluate(environment, exp.operands[1]) if cond.value else evaluate(environment, exp.operands[2])
        evaluated_operator = evaluate(environment, exp.operator)
        evaluated_operands = list(map(partial(evaluate, environment), exp.operands))
        return apply(evaluated_operator, evaluated_operands)
    if isinstance(exp, Section):
        return CompoundClosure(exp.parameters, environment, exp.body)
    if isinstance(exp, PartialCall):
        operands: List[Optional[Expression]] = [None if o is None else evaluate(environment, o) for o in exp.operands]
        return PartialClosure(evaluate(environment, exp.operator), operands)
    if isinstance(exp, (Juxtaposition, Parenthesized)):
        raise RuntimeError("Expression has to be resolved (check_types) before it can be evaluated.")
    raise RuntimeError(f"Unknown expression type to evaluate: {exp}")


def strip_definition_type(d: Definition) -> Expression:
    if isinstance(d, Constant):
        return ConstantClosure({k: strip_definition_type(v) for k, v in d.sub_definitions.items()}, d.expression)
    if isinstance(d, CompoundFunction):
        return CompoundClosure(d.parameters, {k: strip_definition_type(v) for k, v in d.sub_definitions.items()},
                               d.body)
    if isinstance(d, PrimitiveFunction):
        return PrimitiveClosure(d.parameters, {k: strip_definition_type(v) for k, v in d.sub_definitions.items()},
                                d.impl)
    assert False


def definitions_to_expressions(definitions: Dict[str, Definition]) -> Dict[str, Expression]:
    return dict(zip(definitions, map(strip_definition_type, definitions.values())))


def interpret(definitions: Dict[str, Definition]) -> Expression:
    """Evaluates `main` of already type-checked (resolved) definitions."""
    main = definitions["main"]
    assert isinstance(main, Constant)
    env = definitions_to_expressions(default_environment() | definitions)
    return evaluate(env, Variable("main"))
