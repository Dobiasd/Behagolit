"""The type checker. It runs after parsing, so it never decides how an expression is structured.

Types are compared by unification: the type checker uses flexible type variables for the types it has yet to find
out (the type variables of a generic function at each use, and the parameters of lambdas without annotations).
A function without an effect fits where a function with that effect is expected (not the other way around).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Optional, Set, Tuple

from .errors import BehagolitError, TypeCheckException
from .lexing import is_operator
from .syntax import Type, TypeName, TypeVariable, FunctionType, Expression, Literal, Variable, Call, Lambda, \
    Sequence, Let, Guard, Pattern, ConstructorPattern, LiteralPattern, WILDCARD, Definition, TypeDefinitions, \
    Position, INTEGER, STRING, BOOLEAN, NONE, describe, \
    BUILT_IN_TYPES, \
    SECTION_PARAMETER, is_effect_variable, is_flexible, type_to_str, type_variables, substitute, type_names, \
    effects_to_str, function_type

Effects = FrozenSet[str]


class TypeContext:
    def __init__(self) -> None:
        self.bindings: Dict[str, Type] = {}
        # Flexible effect variables only grow: each one is bound to the effects passed in so far.
        self.effect_bindings: Dict[str, Effects] = {}
        # A flexible effect variable that was accepted where only some effects are allowed must not grow beyond them.
        self.effect_bounds: Dict[str, Effects] = {}
        self.counter = 0

    def snapshot(self) -> Tuple[Dict[str, Type], Dict[str, Effects], Dict[str, Effects]]:
        return dict(self.bindings), dict(self.effect_bindings), dict(self.effect_bounds)

    def restore(self, snapshot: Tuple[Dict[str, Type], Dict[str, Effects], Dict[str, Effects]]) -> None:
        self.bindings, self.effect_bindings, self.effect_bounds = \
            dict(snapshot[0]), dict(snapshot[1]), dict(snapshot[2])

    def fresh(self) -> TypeVariable:
        self.counter += 1
        return TypeVariable(f"?{self.counter}", flexible=True)

    def instantiate(self, t: Type, generic: FrozenSet[str]) -> Tuple[Type, Dict[str, Type]]:
        """Replaces the given type and effect variables with fresh flexible ones."""
        mapping: Dict[str, Type] = {name: self.fresh() for name in sorted(generic)}
        return substitute(t, mapping), mapping

    def resolve(self, t: Type) -> Type:
        """Follows the bindings of a flexible variable (only at the top level)."""
        while isinstance(t, TypeVariable) and t.flexible and t.name in self.bindings:
            t = self.bindings[t.name]
        return t

    def resolve_effects(self, effects: Effects, keep_open: bool = False) -> Effects:
        """Replaces flexible effect variables by what they are bound to. Open ones (which may still grow)
        are kept only if `keep_open`."""
        result: Set[str] = set()
        for effect in effects:
            if is_flexible(effect):
                result |= self.resolve_effects(self.effect_bindings.get(effect, frozenset()), keep_open)
                if keep_open:
                    result.add(effect)
            else:
                result.add(effect)
        return frozenset(result)

    def zonk(self, t: Type) -> Type:
        """Applies all bindings, also nested ones."""
        t = self.resolve(t)
        if isinstance(t, TypeName):
            return TypeName(t.name, tuple(map(self.zonk, t.args)))
        if isinstance(t, FunctionType):
            return FunctionType(self.zonk(t.param), self.zonk(t.result), self.resolve_effects(t.effects, True))
        return t

    def show(self, t: Type) -> str:
        return type_to_str(self.zonk(t))

    def fits(self, actual: Type, expected: Type) -> bool:
        """Checks (and binds flexible variables), undoing the bindings if it does not fit."""
        snapshot = self.snapshot()
        if self._fits(actual, expected):
            return True
        self.restore(snapshot)
        return False

    def fits_effects(self, actual: Effects, expected: Effects) -> bool:
        """`actual` effects are allowed where `expected` ones are, maybe by growing a flexible variable of
        `expected`."""
        expected_open = sorted(e for e in self.resolve_effects(expected, keep_open=True) if is_flexible(e))
        if not expected_open:
            # The open variables of `actual` may grow later, but only within what's expected.
            bound = self.resolve_effects(expected)
            for variable in self.resolve_effects(actual, keep_open=True):
                if is_flexible(variable):
                    self.effect_bounds[variable] = self.effect_bounds.get(variable, bound) & bound
        missing = self.resolve_effects(actual) - self.resolve_effects(expected)
        if not missing:
            return True
        if not expected_open:
            return False
        variable = expected_open[0]
        if variable in self.effect_bounds and not missing <= self.effect_bounds[variable]:
            return False
        self.effect_bindings[variable] = self.effect_bindings.get(variable, frozenset()) | missing
        return True

    def occurs(self, var: TypeVariable, t: Type) -> bool:
        t = self.resolve(t)
        if t == var:
            return True
        if isinstance(t, TypeName):
            return any(self.occurs(var, a) for a in t.args)
        if isinstance(t, FunctionType):
            return self.occurs(var, t.param) or self.occurs(var, t.result)
        return False

    def bind(self, var: TypeVariable, t: Type) -> bool:
        if self.occurs(var, t):
            return False
        self.bindings[var.name] = t
        return True

    def _fits(self, actual: Type, expected: Type) -> bool:
        actual, expected = self.resolve(actual), self.resolve(expected)
        if actual == expected:
            return True
        if isinstance(expected, TypeVariable) and expected.flexible:
            return self.bind(expected, actual)
        if isinstance(actual, TypeVariable) and actual.flexible:
            return self.bind(actual, expected)
        if isinstance(actual, TypeName) and isinstance(expected, TypeName):
            # Type arguments must be the same (invariant).
            return actual.name == expected.name and len(actual.args) == len(expected.args) \
                and all(self._fits(a, e) and self._fits(e, a) for a, e in zip(actual.args, expected.args))
        if isinstance(actual, FunctionType) and isinstance(expected, FunctionType):
            # Parameters first: they can bind effect variables that the effects are compared with.
            return self._fits(expected.param, actual.param) and self._fits(actual.result, expected.result) \
                and self.fits_effects(actual.effects, expected.effects)
        return False


@dataclass(frozen=True)
class Entry:
    """What the type checker knows about a name: its type, the type variables to instantiate at each use
    (if it's generic), and the effects of using it (an effectful constant like `readLine` has them)."""
    type: Type
    generic: FrozenSet[str] = frozenset()
    effects: Effects = frozenset()


class Environment:
    def __init__(self, names: Dict[str, Entry], parent: Optional[Environment] = None) -> None:
        self.names = names
        self.parent = parent

    def lookup(self, name: str) -> Entry:
        env: Optional[Environment] = self
        while env is not None:
            if name in env.names:
                return env.names[name]
            env = env.parent
        raise TypeCheckException(f"Unknown name `{name}`.")


def entry(definition: Definition, rigid: FrozenSet[str]) -> Entry:
    """The type variables of an enclosing definition are fixed (rigid) inside it, all others are generic."""
    if definition.params:
        return Entry(definition.type, type_variables(definition.type) - rigid)
    t = definition.result_type
    return Entry(t, (type_variables(t) | {e for e in definition.effects if is_effect_variable(e)}) - rigid,
                 definition.effects)


def entries(definitions: Dict[str, Definition], rigid: FrozenSet[str]) -> Dict[str, Entry]:
    return {name: entry(d, rigid) for name, d in definitions.items()}


def literal_type(value: object) -> Type:
    if value is None:
        return NONE
    if isinstance(value, bool):
        return BOOLEAN
    if isinstance(value, int):
        return INTEGER
    return STRING


def error_at(message: str, position: Position) -> TypeCheckException:
    return TypeCheckException(message, position=position)


class Checker:
    def __init__(self, types: TypeDefinitions) -> None:
        self.types = types

    def check_exists(self, t: Type, line: Optional[int] = None) -> None:
        for named in type_names(t):
            if named.name in BUILT_IN_TYPES:
                expected_args = 0
            elif named.name in self.types:
                expected_args = len(self.types[named.name].params)
            else:
                raise TypeCheckException(f"Unknown type `{named.name}`.", line)
            if expected_args != len(named.args):
                raise TypeCheckException(
                    f"`{named.name}` needs {expected_args} type arguments, but got {len(named.args)}.", line)

    def check_type_definitions(self, types: Optional[TypeDefinitions] = None) -> None:
        for td in (types if types is not None else self.types).values():
            if td.name in BUILT_IN_TYPES:
                raise TypeCheckException(f"The type `{td.name}` is built in.", td.line)
            for constructor in td.constructors:
                for field_name, field_type in constructor.fields:
                    self.check_exists(field_type, td.line)
                    unknown = type_variables(field_type) - set(td.params)
                    if unknown:
                        raise TypeCheckException(
                            f"Unknown type variable `{sorted(unknown)[0]}` in `{td.name}`. "
                            f"Declare it like `{td.name}[{', '.join(td.params + sorted(unknown))}]`.", td.line)

    def check_definition(self, definition: Definition, env: Environment, rigid: FrozenSet[str]) -> None:
        try:
            self._check_definition(definition, env, rigid)
        except BehagolitError as e:
            e.locate(definition.line, definition.name)
            raise

    def _check_definition(self, definition: Definition, env: Environment, outer_rigid: FrozenSet[str]) -> None:
        for param in definition.params:
            assert param.type is not None
            self.check_exists(param.type)
        self.check_exists(definition.result_type)
        rigid = outer_rigid | type_variables(definition.type)
        param_variables = frozenset().union(*(type_variables(p.type) for p in definition.params if p.type))
        for effect in definition.effects:
            if is_effect_variable(effect) and effect not in param_variables | outer_rigid:
                raise TypeCheckException(
                    f"The effect variable `{effect}` must stand for the effects of a parameter, "
                    f"like `e` in `f:(a -> b ! e)`.")
        if definition.body is None:
            return
        inner = Environment({p.name: Entry(p.type) for p in definition.params if p.type}, env)
        local = Environment(entries(definition.where, rigid), inner)
        for sub_definition in definition.where.values():
            self.check_definition(sub_definition, local, rigid)
        context = TypeContext()
        expression_checker = ExpressionChecker(self, context)
        body_type, effects = expression_checker.infer(definition.body, local, definition.result_type)
        if not context.fits(body_type, definition.result_type):
            message = f"`{definition.name}` should be {type_to_str(definition.result_type)}, " \
                      f"but `{definition.body.source}` is {context.show(body_type)}."
            raise error_at(message + section_explanation(definition.body, definition.result_type),
                           definition.body.position)
        expression_checker.check_steps()
        undeclared = context.resolve_effects(effects) - definition.effects
        if undeclared:
            shown = ", ".join(sorted(undeclared))
            raise TypeCheckException(
                f"`{definition.name}` has the effect{'s' if len(undeclared) > 1 else ''} {shown}, but does not "
                f"declare {'them' if len(undeclared) > 1 else 'it'}. Write `! {shown}` after its type.")


def rename_effect(effect: str, mapping: Dict[str, Type]) -> str:
    replacement = mapping.get(effect)
    return replacement.name if isinstance(replacement, TypeVariable) else effect


def section_explanation(exp: Expression, expected: Type) -> str:
    """Why an expression is a function, if a non-function is expected."""
    if isinstance(exp, Lambda) and exp.params[0].name == SECTION_PARAMETER and not isinstance(expected, FunctionType):
        name = exp.source.split()[0] if exp.source else "it"
        return f" (It starts with `{name}`, which is missing its left argument, so it is a function of that argument.)"
    return ""


def left_argument_hint(call: Expression, arg: Expression) -> str:
    """For `show [1, 2] takeWhile (< 3)` with a prefix `show`: `show` takes only `[1, 2]`."""
    if not isinstance(call, Call) or not isinstance(call.function, Variable) or is_operator(call.function.name) \
            or not isinstance(arg, Call) \
            or not isinstance(arg.function, Variable) or arg.function.position != arg.position \
            or arg.position is None or call.function.position is None or arg.position > call.function.position:
        return ""
    return f" (`{arg.function.source}` takes its arguments as single atoms, so `{arg.source}` is the left argument " \
           f"of `{call.function.source}`.)"


def missing_left_hint(call: Call, index: int) -> str:
    """For `intToStr 5` with a postfix `intToStr`: it's a section, so `5` is one argument too many."""
    first = call.args[0]
    if index != 1 or len(call.args) != 2 or not isinstance(first, Variable) or first.name != SECTION_PARAMETER:
        return ""
    name, arg = call.function.source, call.args[1].source
    if " " in arg and not (arg.startswith("[") or arg.startswith('"') and arg.count('"') == 2):
        arg = f"({arg})"
    return f" (`{name}` takes its argument from its left. Write `{arg} {name}`.)"


class ExpressionChecker:
    def __init__(self, checker: Checker, context: TypeContext) -> None:
        self.checker = checker
        self.context = context
        # The steps of sequences whose values are not used, to check that they have effects.
        self.steps: List[Tuple[Expression, Type, Effects]] = []

    def check_steps(self) -> None:
        """A step without effects whose value is not used does nothing, so it's a mistake, unless its value is
        `none` (like `| bad -> fail "..." | else -> none`, which can only fail). This is checked at the end, when the
        effect variables are known."""
        for step, t, effects in self.steps:
            if self.context.resolve_effects(effects) or self.context.fits(t, NONE):
                continue
            raise error_at(f"The value of `{step.source}` is not used, and it has no effects.", step.position)

    def infer(self, exp: Expression, env: Environment, hint: Optional[Type] = None) -> Tuple[Type, Effects]:
        """The type of an expression and the effects of evaluating it.
        `hint` is the type that is expected, which gives the parameters of a lambda their types."""
        if isinstance(exp, Literal):
            return literal_type(exp.value), frozenset()
        if isinstance(exp, Variable):
            try:
                found = env.lookup(exp.name)
            except TypeCheckException as e:
                raise error_at(e.message, exp.position) from None
            t, mapping = self.context.instantiate(found.type, found.generic)
            return t, frozenset(rename_effect(e, mapping) for e in found.effects)
        if isinstance(exp, Lambda):
            return self.infer_lambda(exp, env, hint)
        if isinstance(exp, Sequence):
            first_type, first_effects = self.infer(exp.first, env)
            self.steps.append((exp.first, first_type, first_effects))
            t, second_effects = self.infer(exp.second, env, hint)
            return t, first_effects | second_effects
        if isinstance(exp, Let):
            value_type, value_effects = self.infer(exp.value, env)
            t, body_effects = self.infer(exp.body, Environment({exp.name: Entry(value_type)}, env), hint)
            return t, value_effects | body_effects
        if isinstance(exp, Guard):
            return self.infer_guard(exp, env, hint)
        if isinstance(exp, Call):
            return self.infer_call(exp, env)
        raise TypeCheckException(f"Unknown expression {exp}.")

    def infer_guard(self, exp: Guard, env: Environment, hint: Optional[Type]) -> Tuple[Type, Effects]:
        effects: Effects = frozenset()
        case_envs: List[Environment] = []
        for condition, _ in exp.cases:
            if isinstance(condition, Pattern):
                pattern_env, condition_effects = self.infer_pattern(condition, env)
                case_envs.append(pattern_env)
                effects |= condition_effects
                continue
            case_envs.append(env)
            t, condition_effects = self.infer(condition, env, BOOLEAN)
            if not self.context.fits(t, BOOLEAN):
                raise error_at(f"The condition `{condition.source}` of the guard should be Boolean, but is "
                               f"{self.context.show(t)}.", condition.position)
            effects |= condition_effects
        values = [value for _, value in exp.cases] + [exp.otherwise]
        result: Type = self.context.fresh()
        for value, value_env in zip(values, case_envs + [env]):
            t, value_effects = self.infer(value, value_env, hint if hint is not None else result)
            if not self.context.fits(t, result):
                raise error_at(f"The cases of a guard must have the same type, but `{values[0].source}` is "
                               f"{self.context.show(result)}, and `{value.source}` is {self.context.show(t)}.",
                               value.position)
            effects |= value_effects
        return result, effects

    def infer_pattern(self, pattern: Pattern, env: Environment) -> Tuple[Environment, Effects]:
        """`subject is Constructor fields`: the subject must be of the constructor's type. The names in the pattern
        get the types of the parts of the value they stand for."""
        subject_type, effects = self.infer(pattern.subject, env)
        names: Dict[str, Entry] = {}
        self.check_pattern(pattern.pattern, subject_type, f"`{pattern.subject.source}`", names)
        return (Environment(names, env) if names else env), effects

    def check_pattern(self, pattern: ConstructorPattern, subject_type: Type, subject: str,
                      names: Dict[str, Entry]) -> None:
        owner = next((td for td in self.checker.types.values()
                      for c in td.constructors if c.name == pattern.constructor), None)
        if owner is None:
            raise error_at(f"`{pattern.constructor}` is not a constructor.", pattern.position)
        constructor = next(c for c in owner.constructors if c.name == pattern.constructor)
        if pattern.fields and len(pattern.fields) != len(constructor.fields):
            fields = " ".join(name for name, _ in constructor.fields)
            raise error_at(f"`{pattern.constructor}` has {len(constructor.fields)} field(s) ({fields}), but the "
                           f"pattern `{pattern.source}` has {len(pattern.fields)}. Give all of them (`_` for a "
                           f"field that doesn't matter), or none.", pattern.position)
        mapping: Dict[str, Type] = {p: self.context.fresh() for p in owner.params}
        expected = substitute(owner.type, mapping)
        if not self.context.fits(subject_type, expected):
            raise error_at(f"{subject} is {self.context.show(subject_type)}, so it can't be a "
                           f"`{pattern.constructor}` (that's a {type_to_str(owner.type)}).", pattern.position)
        for field_pattern, (field_name, field_type) in zip(pattern.fields, constructor.fields):
            t = substitute(field_type, mapping)
            part = f"The field `{field_name}` of `{pattern.constructor}`"
            if isinstance(field_pattern, ConstructorPattern):
                self.check_pattern(field_pattern, t, part, names)
            elif isinstance(field_pattern, LiteralPattern):
                literal = Literal(field_pattern.value)
                literal_type = BOOLEAN if isinstance(field_pattern.value, bool) else \
                    INTEGER if isinstance(field_pattern.value, int) else STRING
                if not self.context.fits(t, literal_type):
                    raise error_at(f"{part} is {self.context.show(t)}, so it can't be `{describe(literal)}`.",
                                   field_pattern.position)
            elif field_pattern != WILDCARD:
                names[field_pattern] = Entry(t)

    def infer_lambda(self, exp: Lambda, env: Environment, hint: Optional[Type]) -> Tuple[Type, Effects]:
        expected = self.context.zonk(hint) if hint is not None else None
        param_types: List[Type] = []
        for param in exp.params:
            expected_param: Optional[Type] = None
            if isinstance(expected, FunctionType):
                expected_param, expected = expected.param, self.context.resolve(expected.result)
            else:
                expected = None
            if param.type is not None:
                self.checker.check_exists(param.type)
                param_types.append(param.type)
            else:
                param_types.append(expected_param if expected_param is not None else self.context.fresh())
        inner = Environment({p.name: Entry(t) for p, t in zip(exp.params, param_types)}, env)
        body_type, effects = self.infer(exp.body, inner, expected)
        # Creating a lambda has no effects. They happen when it's called.
        return function_type(param_types, body_type, effects), frozenset()

    def infer_call(self, exp: Call, env: Environment) -> Tuple[Type, Effects]:
        function, effects = self.infer(exp.function, env)
        for index, arg in enumerate(exp.args):
            function = self.context.resolve(function)
            if isinstance(function, TypeVariable) and function.flexible:
                # A function whose type is not known yet, like a parameter of a lambda.
                param, result, effect = self.context.fresh(), self.context.fresh(), self.context.fresh()
                self.context.bind(function, FunctionType(param, result, frozenset({effect.name})))
                function = self.context.resolve(function)
            if not isinstance(function, FunctionType):
                if index == 0:
                    raise error_at(
                        f"`{exp.function.source}` is {self.context.show(function)}, not a function, so it can't be "
                        f"applied to `{arg.source}` in `{exp.source}`." + self.prefix_hint(exp.function, arg, env),
                        arg.position)
                raise error_at(
                    f"`{exp.function.source}` takes {index} argument{'s' if index > 1 else ''}, but gets "
                    f"{len(exp.args)} in `{exp.source}`." + missing_left_hint(exp, index), arg.position)
            arg_type, arg_effects = self.infer_argument(arg, env, function.param)
            if not self.context.fits(arg_type, function.param):
                resolved = self.context.resolve(arg_type)
                if isinstance(exp.function, Variable) and exp.function.source == "[" and \
                        isinstance(resolved, TypeName) and resolved.args:
                    expected_list = self.context.resolve(function.param)
                    element = expected_list
                    if isinstance(expected_list, TypeName) and expected_list.args:
                        element = expected_list.args[0]
                    raise error_at(
                        f"The elements of a list must have the same type, but `{exp.args[0].source}` is "
                        f"{self.context.show(element)}, and the elements after it are "
                        f"{self.context.show(resolved.args[0])}.", arg.position)
                raise error_at(
                    f"Argument `{arg.source}` of type {self.context.show(arg_type)} does not fit parameter of type "
                    f"{self.context.show(function.param)} of `{exp.function.source}`."
                    + section_explanation(arg, self.context.resolve(function.param)) + left_argument_hint(exp, arg),
                    arg.position)
            effects |= arg_effects | function.effects
            function = function.result
        return function, effects


    def prefix_hint(self, value: Expression, arg: Expression, env: Environment) -> str:
        """For `c isWord` with a prefix `isWord`: the name is an argument of `c`, not applied to it."""
        if not isinstance(arg, Variable) or arg.source != arg.name:
            return ""
        snapshot = self.context.snapshot()
        try:
            t = self.context.resolve(self.infer(arg, env)[0])
        except TypeCheckException:
            return ""
        finally:
            self.context.restore(snapshot)
        if not isinstance(t, FunctionType):
            return ""
        return f" (`{arg.name}` takes no argument from its left. Write `{arg.name} {value.source}`, " \
               f"or `{value.source} |> {arg.name}`.)"

    def infer_argument(self, arg: Expression, env: Environment, param: Type) -> Tuple[Type, Effects]:
        """A lambda is checked with the type of the parameter, so its parameters get their types from there. If that
        fails, its type on its own tells better what's wrong, e.g., for the section `(map square)` passed where an
        `(Integer -> Integer)` is expected."""
        snapshot = self.context.snapshot()
        try:
            return self.infer(arg, env, param)
        except TypeCheckException:
            if not isinstance(arg, Lambda):
                raise
            self.context.restore(snapshot)
            try:
                return self.infer(arg, env)
            except TypeCheckException:
                pass
            self.context.restore(snapshot)
            return self.infer(arg, env, param)


def check_program(definitions: Dict[str, Definition], types: TypeDefinitions, env: Environment,
                  own_types: Optional[TypeDefinitions] = None) -> Environment:
    """Checks the definitions of a program, and its own types (by default, all `types`). Returns the environment with
    the definitions, for checking expressions later."""
    checker = Checker(types)
    checker.check_type_definitions(own_types)
    global_env = Environment(entries(definitions, frozenset()), env)
    for definition in definitions.values():
        checker.check_definition(definition, global_env, frozenset())
    return global_env


def check_expression(exp: Expression, types: TypeDefinitions, env: Environment) -> Tuple[str, Effects]:
    context = TypeContext()
    expression_checker = ExpressionChecker(Checker(types), context)
    t, effects = expression_checker.infer(exp, env)
    expression_checker.check_steps()
    return context.show(t), context.resolve_effects(effects)


def infer_expression(exp: Expression, types: TypeDefinitions, env: Environment) -> Tuple[Entry, Effects]:
    """The type of an expression (generic in what's still unknown, like `a` in `Empty`'s `List[a]`), and the effects
    of evaluating it. Effect variables that are still open stand for no effects."""
    context = TypeContext()
    expression_checker = ExpressionChecker(Checker(types), context)
    t, effects = expression_checker.infer(exp, env)
    expression_checker.check_steps()
    names: Dict[str, str] = {}
    taken = type_variables(context.zonk(t))

    def rename(name: str) -> str:
        if name not in names:
            names[name] = next(n for n in (chr(c) for c in range(ord("a"), ord("z") + 1))
                               if n not in taken and n not in names.values())
        return names[name]

    def generalize(t: Type) -> Type:
        if isinstance(t, TypeVariable) and t.flexible:
            return TypeVariable(rename(t.name))
        if isinstance(t, TypeName):
            return TypeName(t.name, tuple(map(generalize, t.args)))
        if isinstance(t, FunctionType):
            return FunctionType(generalize(t.param), generalize(t.result),
                                frozenset(e for e in t.effects if not is_flexible(e)))
        return t

    generalized = generalize(context.zonk(t))
    return Entry(generalized, frozenset(names.values())), context.resolve_effects(effects)


__all__ = ["check_program", "check_expression", "infer_expression", "Environment", "Entry", "entries",
           "effects_to_str"]
