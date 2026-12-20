"""Ubiquefix resolution: turns juxtapositions like `xs map square sum` into explicit calls, and type checks them.

The rules (see Ubiquefix.md for the motivation):

Every function has a shape: k parameters taken from the left of its name and m from the right.
A definition declares it with a `_` among its parameters, e.g. `map:IntList xs:IntList _ f:(Integer -> Integer)`.
Without `_` a function is prefix (k = 0).

An expression is a sequence of atoms (literals, names, parenthesized expressions), read from left to right
with a stack of finished values and at most one "head", i.e., a function still waiting for right arguments.

1. If a head waits for right arguments, the next atom becomes its next argument, as a whole.
2. Otherwise the atom is "dispatched":
   - A non-function value is pushed onto the stack.
   - A function takes its k left arguments from the stack (nearest value into the nearest parameter),
     then becomes the head, waiting for its m right arguments.
     Left arguments missing on the stack become parameters of the whole expression (a section),
     e.g. `% 3 == 0` is a function of the value left of `%`.
3. When a head has all its right arguments, the result of the call is dispatched again (rule 2).
   That's how a function returning a function keeps consuming atoms (currying).
4. `|>` ends the expression on its left, which has to be one value, and passes it as the first argument
   to the function after it: `x |> f a` is `(f) x a`.
5. At the end, a waiting head becomes a partial application (open parameters on the right),
   and exactly one value must be on the stack.

A parenthesized bare name like `(plus)` loses its fixity, i.e., it is a prefix function then.
The shape of a function-typed parameter comes from its type annotation, e.g. `f:(Integer _ -> Integer)`.

Types never choose between parses. They only provide the shape of values that are not bare names
(e.g., results of calls). Every argument is type checked as soon as it is taken.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

from .built_ins import default_environment
from .lexing import operator_precedence
from .errors import TypeCheckException, UbiquefixException, BehagolitError
from .expressions import Expression, Definition, Constant, CompoundFunction, PrimitiveFunction, Juxtaposition, \
    Parenthesized, Variable, PrimitiveExpression, Call, PartialCall, Section
from .type_checking import TypeContext, TypeDefinitions, derive_type
from .type_signatures import TypeSignature, TypeSignatureFunction, TypeSignaturePrimitive, type_variables, \
    type_to_str, is_effect_variable


@dataclass(frozen=True)
class ScopeEntry:
    type_sig: TypeSignature
    # The type variables that get fresh flexible variables on each use (empty for parameters,
    # whose type variables belong to the enclosing definition).
    generic: FrozenSet[str] = frozenset()
    # Effects of evaluating it (only for effectful constants).
    effects: FrozenSet[str] = frozenset()
    # Only for operators, see `operator_precedence`.
    precedence: Optional[int] = None


Scope = Dict[str, ScopeEntry]

PIPE = "|>"


@dataclass(frozen=True)
class Typed:
    exp: Expression
    type_sig: TypeSignature
    # For error messages: the source code it came from,
    # and an explanation of a surprising type, e.g., why an expression is a function.
    source: Optional[str] = None
    note: Optional[str] = None
    # Effects that happen when the expression is evaluated.
    effects: FrozenSet[str] = frozenset()
    # Set if it is a built-in operator written as a bare name, e.g. `+`, but not `(+)`.
    precedence: Optional[int] = None

    def shown(self) -> str:
        return self.source or describe(self.exp)


@dataclass
class Pending:
    """A function that got its left arguments and is waiting for its right ones."""
    function: Typed
    left: List[Typed]
    right: List[Typed]
    # The source code of the call so far, in the order in which it is written.
    source: List[str]
    # Where the call starts in the source, for error messages.
    position: Optional[Tuple[int, int]] = None

    @property
    def function_type(self) -> TypeSignatureFunction:
        assert isinstance(self.function.type_sig, TypeSignatureFunction)
        return self.function.type_sig

    @property
    def right_arity(self) -> int:
        return len(self.function_type.params) - self.function_type.left_arity


def describe(exp: Expression) -> str:
    """Shows source code (atoms), or how it was resolved: `[f a b]` is a call, `?` an open parameter,
    and `{#1 -> ...}` a section with the parameter `#1`."""
    if isinstance(exp, Variable):
        return exp.name
    if isinstance(exp, PrimitiveExpression):
        if exp.value is None:
            return "none"
        if isinstance(exp.value, bool):
            return str(exp.value).lower()
        if isinstance(exp.value, str):
            return '"' + exp.value.encode("unicode_escape").decode() + '"'
        return str(exp.value)
    if isinstance(exp, Parenthesized):
        return f"({describe(exp.inner)})"
    if isinstance(exp, Juxtaposition):
        return " ".join(map(describe, exp.atoms))
    if isinstance(exp, Call):
        return f"[{describe(exp.operator)} {' '.join(map(describe, exp.operands))}]"
    if isinstance(exp, PartialCall):
        return f"[{describe(exp.operator)} {' '.join('?' if o is None else describe(o) for o in exp.operands)}]"
    if isinstance(exp, Section):
        return f"{{{' '.join(exp.parameters)} -> {describe(exp.body)}}}"
    return str(exp)


def with_note(message: str, typed: Typed) -> str:
    """Appends the note of the offending expression, if any."""
    return f"{message}. {typed.note}." if typed.note else f"{message}."


class ExpressionResolver:
    """Resolves atoms from left to right. An operator's right operand is resolved by a nested resolver,
    which stops at the next operator that does not bind tighter (`stop_level`)."""

    def __init__(self, scope: Scope, types: TypeContext, stop_level: Optional[int] = None) -> None:
        self.scope = scope
        self.types = types
        self.stop_level = stop_level
        self.stack: List[Typed] = []
        self.head: Optional[Pending] = None
        self.piped: Optional[Typed] = None
        self.placeholders: List[Typed] = []
        self.section_operator: Optional[str] = None
        self.effects: Set[str] = set()

    @property
    def nested(self) -> bool:
        return self.stop_level is not None

    def run(self, atoms: Sequence[Expression], pos: int) -> int:
        """Consumes atoms starting at `pos`. Returns the position after the last consumed one."""
        while pos < len(atoms):
            atom = atoms[pos]
            if is_pipe(atom):
                if self.nested:
                    break
                self.start_pipe(atoms)
                pos += 1
                continue
            typed = resolve_atom(atom, self.scope, self.types)
            if self.piped is None and self.head is None and typed.precedence is not None:
                if self.nested and typed.precedence <= (self.stop_level or 0):
                    break
                self.effects |= typed.effects
                pos = self.apply_operator(typed, atoms, pos + 1)
                continue
            self.effects |= typed.effects
            if self.piped is not None:
                self.continue_pipe(typed)
            elif self.head is not None:
                self.add_right_argument(typed)
            else:
                self.dispatch(typed)
            pos += 1
        return pos

    def apply_operator(self, operator: Typed, atoms: Sequence[Expression], pos: int) -> int:
        """`a + b * c`: the right operand of `+` is `b * c`, because `*` binds tighter."""
        self.dispatch(operator)
        if self.head is None:
            return pos
        operand_resolver = ExpressionResolver(self.scope, self.types, operator.precedence)
        end = operand_resolver.run(atoms, pos)
        if end > pos:
            self.effects |= operand_resolver.effects
            self.add_right_argument(operand_resolver.single_value(atoms[pos:end]))
        return end

    def resolve(self, atoms: Sequence[Expression]) -> Typed:
        if len(atoms) == 1 and not is_pipe(atoms[0]):
            return resolve_atom(atoms[0], self.scope, self.types)
        self.run(atoms, 0)
        if self.piped is not None:
            raise UbiquefixException(f"`{PIPE}` needs a function on its right.")
        result = self.single_value(atoms)
        if not self.placeholders:
            return replace(result, effects=frozenset(self.effects))
        params = [p.exp.name for p in self.placeholders if isinstance(p.exp, Variable)]
        missing = "its left argument" if len(params) == 1 else f"{len(params)} left arguments"
        # The effects happen when the section is called, not when it is created.
        return Typed(Section(params, result.exp, position=atoms[0].position),
                     TypeSignatureFunction([p.type_sig for p in self.placeholders], result.type_sig, len(params),
                                           frozenset(self.effects)),
                     describe(Juxtaposition(atoms)),
                     f"It is a function, because `{self.section_operator}` is missing {missing}")

    def single_value(self, atoms: Sequence[Expression]) -> Typed:
        if self.head is not None:
            self.stack.append(to_value(self.head))
            self.head = None
        if len(self.stack) != 1:
            values = ", ".join(f"`{t.shown()}`" for t in self.stack)
            raise UbiquefixException(
                f"`{' '.join(map(describe, atoms))}` does not resolve to a single value, but to {values}. "
                f"Are parentheses or an operator missing?",
                position=(self.stack[1].exp.position if len(self.stack) > 1 else atoms[0].position))
        return self.stack.pop()

    def start_pipe(self, atoms: Sequence[Expression]) -> None:
        if self.piped is not None or (not self.stack and self.head is None):
            raise UbiquefixException(f"`{PIPE}` needs a value on its left.")
        self.piped = self.single_value(atoms)

    def continue_pipe(self, function: Typed) -> None:
        piped = self.piped
        assert piped is not None
        self.piped = None
        sig = self.types.resolve(function.type_sig)
        if not isinstance(sig, TypeSignatureFunction):
            raise UbiquefixException(f"`{PIPE}` needs a function on its right, not `{function.shown()}`.")
        self.dispatch(replace(function, type_sig=replace(sig, left_arity=0)))
        assert self.head is not None
        self.head.source = [piped.shown(), PIPE, function.shown()]
        self.head.position = piped.exp.position or self.head.position
        self.add_right_argument(piped, show=False)

    def check_argument(self, pending: Pending, arg: Typed, index: int) -> Typed:
        param_type = pending.function_type.params[index]
        if not self.types.fits(arg.type_sig, param_type) and not self.types.widen(param_type, arg.type_sig):
            shown_type = self.types.show(param_type)
            raise TypeCheckException(with_note(
                f"`{describe(pending.function.exp)}` expects {shown_type} as argument {index + 1}, "
                f"but `{arg.shown()}` is {self.types.show(arg.type_sig)}", arg),
                position=(arg.exp.position or pending.position))
        return arg

    def dispatch(self, typed: Typed, is_result: bool = False) -> None:
        sig = self.types.resolve(typed.type_sig)
        # A value whose type is still an unknown type variable is not a function (see Ubiquefix.md).
        if not isinstance(sig, TypeSignatureFunction) or (sig.left_arity == 0 and len(sig.params) == 0):
            self.stack.append(typed)
            return
        k = sig.left_arity
        if is_result and len(self.stack) < k:
            # A returned function only takes left arguments that are there. Otherwise, it's just a value.
            self.stack.append(typed)
            return
        typed = replace(typed, type_sig=sig)
        pending = Pending(typed, [], [], [], typed.exp.position)
        taken = self.stack[len(self.stack) - min(k, len(self.stack)):]
        del self.stack[len(self.stack) - len(taken):]
        missing = [self.placeholder(param, typed) for param in sig.params[:k - len(taken)]]
        pending.left = [self.check_argument(pending, arg, i) for i, arg in enumerate(missing + taken)]
        pending.source = [arg.shown() for arg in taken] + [typed.shown()]
        if taken and taken[0].exp.position:
            pending.position = taken[0].exp.position
        if pending.right_arity == 0:
            self.finish(pending)
        else:
            self.head = pending

    def placeholder(self, param_type: TypeSignature, function: Typed) -> Typed:
        if self.nested:
            raise UbiquefixException(f"`{function.shown()}` is missing its left argument.",
                                     position=(function.exp.position))
        if self.section_operator is None:
            self.section_operator = function.shown()
        # `#` can not appear in names written by the user, so the parameter never hides one of them.
        typed = Typed(Variable(f"#{len(self.placeholders) + 1}"), param_type)
        self.placeholders.append(typed)
        return typed

    def add_right_argument(self, arg: Typed, show: bool = True) -> None:
        head = self.head
        assert head is not None
        index = head.function_type.left_arity + len(head.right)
        head.right.append(self.check_argument(head, arg, index))
        if show:
            head.source.append(arg.shown())
        if len(head.right) == head.right_arity:
            self.head = None
            self.finish(head)

    def finish(self, pending: Pending) -> None:
        args = pending.left + pending.right
        # Effect variables in it are resolved at the end of the definition, when all arguments are known.
        self.effects |= pending.function_type.effects
        call = Call(pending.function.exp, [arg.exp for arg in args], position=pending.position)
        self.dispatch(Typed(call, pending.function_type.return_type, " ".join(pending.source)), is_result=True)


def to_value(pending: Pending) -> Typed:
    """A head that did not get all its right arguments becomes a partially applied function value."""
    if not pending.left and not pending.right:
        return pending.function
    sig = pending.function_type
    operands: List[Optional[Expression]] = [arg.exp for arg in pending.left + pending.right]
    open_params = sig.params[len(operands):]
    operands += [None] * len(open_params)
    return Typed(PartialCall(pending.function.exp, operands, position=pending.position),
                 TypeSignatureFunction(open_params, sig.return_type, effects=sig.effects), " ".join(pending.source))


def is_pipe(atom: Expression) -> bool:
    return isinstance(atom, Variable) and atom.name == PIPE


def resolve_atom(atom: Expression, scope: Scope, types: TypeContext) -> Typed:
    if isinstance(atom, PrimitiveExpression):
        return Typed(atom, derive_type(atom), describe(atom))
    if isinstance(atom, Variable):
        entry = scope.get(atom.name)
        if entry is None:
            raise TypeCheckException(f"Unknown name `{atom.name}`.", position=(atom.position))
        return Typed(atom, types.instantiate(entry.type_sig, entry.generic), atom.name, effects=entry.effects,
                     precedence=entry.precedence)
    if isinstance(atom, Parenthesized):
        inner = resolve_expression(atom.inner, scope, types)
        sig = types.resolve(inner.type_sig)
        if isinstance(atom.inner, Variable) and isinstance(sig, TypeSignatureFunction):
            return Typed(inner.exp, replace(sig, left_arity=0), describe(atom), effects=inner.effects)
        return replace(inner, exp=replace(inner.exp, position=atom.position), source=describe(atom))
    raise UbiquefixException(f"Unexpected atom: {atom}")


def resolve_expression(exp: Expression, scope: Scope, types: TypeContext) -> Typed:
    atoms = exp.atoms if isinstance(exp, Juxtaposition) else [exp]
    return ExpressionResolver(scope, types).resolve(atoms)


def definition_type(definition: Definition) -> TypeSignature:
    assert isinstance(definition, (Constant, CompoundFunction, PrimitiveFunction))
    return definition.type_sig


def check_effect_variables(definition: Definition, outer: FrozenSet[str]) -> None:
    """An effect variable stands for the effects of a function passed in, so it has to come from a parameter
    (or from an enclosing definition)."""
    variables = {e for e in declared_effects(definition) if is_effect_variable(e)} - outer
    if isinstance(definition, CompoundFunction):
        variables -= set().union(*map(type_variables, definition.type_sig.params))
    if variables:
        raise TypeCheckException(f"The effect variable `{sorted(variables)[0]}` has to appear in a parameter type, "
                                 f"because it stands for the effects of a function passed in.")


def definition_effects(definition: Definition) -> FrozenSet[str]:
    """The effects of evaluating a definition (not of calling it)."""
    return definition.effects if isinstance(definition, Constant) else frozenset()


def declared_effects(definition: Definition) -> FrozenSet[str]:
    """The effects the body of a definition may have."""
    if isinstance(definition, Constant):
        return definition.effects
    assert isinstance(definition, (CompoundFunction, PrimitiveFunction))
    return definition.type_sig.effects


def resolve_definition(name: str, definition: Definition, scope: Scope, types: TypeContext,
                       rigid: FrozenSet[str] = frozenset()) -> Definition:
    """Resolves the body of a definition (and its sub-definitions) and checks its type.
    `rigid` are the type variables of the enclosing definitions."""
    if isinstance(definition, PrimitiveFunction):
        return definition  # only from the standard library and structs, we have to trust it
    try:
        types.check_exists(definition_type(definition))
        check_effect_variables(definition, rigid)
        rigid = rigid | type_variables(definition_type(definition))
        inner_scope = dict(scope)
        if isinstance(definition, CompoundFunction):
            inner_scope |= {param: ScopeEntry(param_type)
                            for param, param_type in zip(definition.parameters, definition.type_sig.params)}
        for sub_name, sub in definition.sub_definitions.items():
            sub_type = definition_type(sub)
            inner_scope[sub_name] = ScopeEntry(sub_type, frozenset(type_variables(sub_type) - rigid),
                                               definition_effects(sub), operator_precedence(sub_name))
        sub_definitions = {sub_name: resolve_definition(sub_name, sub, inner_scope, types, rigid)
                           for sub_name, sub in definition.sub_definitions.items()}
        if isinstance(definition, Constant):
            resolved = resolve_expression(definition.expression, inner_scope, types)
            expected = definition.type_sig
        else:
            assert isinstance(definition, CompoundFunction)
            resolved = resolve_expression(definition.body, inner_scope, types)
            expected = definition.type_sig.return_type
        if not types.fits(resolved.type_sig, expected):
            raise TypeCheckException(with_note(
                f"`{name}` should be {types.show(expected)}, but `{resolved.shown()}` "
                f"is {types.show(resolved.type_sig)}", resolved), position=(resolved.exp.position))
        undeclared = types.resolve_effects(resolved.effects) - declared_effects(definition)
        if undeclared:
            effects = ", ".join(sorted(undeclared))
            needed = ", ".join(sorted(undeclared | declared_effects(definition)))
            raise TypeCheckException(
                f"`{name}` has the effect{'s' if len(undeclared) > 1 else ''} {effects}, but does not declare "
                f"{'them' if len(undeclared) > 1 else 'it'}. Write `! {needed}` after its type.")
    except BehagolitError as e:
        e.locate(definition.line or None, name)
        raise
    if isinstance(definition, Constant):
        return replace(definition, sub_definitions=sub_definitions, expression=resolved.exp)
    return replace(definition, sub_definitions=sub_definitions, body=resolved.exp)


def global_scope(definitions: Dict[str, Definition]) -> Scope:
    """Every global definition is generic in all its type variables."""
    scope = {}
    for name, definition in default_environment().items():
        sig = definition_type(definition)
        scope[name] = ScopeEntry(sig, frozenset(type_variables(sig)), definition_effects(definition),
                                 operator_precedence(name))
    for name, definition in definitions.items():
        sig = definition_type(definition)
        scope[name] = ScopeEntry(sig, frozenset(type_variables(sig)), definition_effects(definition),
                                 operator_precedence(name))
    return scope


def runtime_tags(option: TypeSignature, type_definitions: TypeDefinitions,
                 visiting: FrozenSet[str] = frozenset()) -> Set[str]:
    """What `U.match` looks at to tell options apart at runtime: the struct name or the built-in type."""
    if isinstance(option, TypeSignatureFunction):
        return {"a function"}
    if not isinstance(option, TypeSignaturePrimitive):
        raise TypeCheckException(f"A union option can't be the type variable `{type_to_str(option)}`, "
                                 f"because its values could not be told apart from the other options at runtime. "
                                 f"Wrap it in a struct instead.")
    definition = type_definitions.get(option.name)
    if definition is not None and definition.options is not None:
        if option.name in visiting:
            raise TypeCheckException(f"The union `{option.name}` contains itself.")
        return set().union(*(runtime_tags(o, type_definitions, visiting | {option.name})
                             for o in definition.options))
    return {option.name}


def check_options_are_distinguishable(name: str, type_definitions: TypeDefinitions) -> None:
    seen: Set[str] = set()
    for option in type_definitions[name].options or []:
        tags = runtime_tags(option, type_definitions, frozenset({name}))
        if tags & seen:
            raise TypeCheckException(f"The options of the union `{name}` overlap ({', '.join(sorted(tags & seen))}), "
                                     f"so they could not be told apart at runtime.")
        seen |= tags


def check_types(definitions: Dict[str, Definition], type_definitions: TypeDefinitions,
                imported: Optional[Dict[str, Definition]] = None) -> Dict[str, Definition]:
    """Resolves the ubiquefix notation in all definitions and type checks them.
    `imported` definitions (the prelude) can be used, and are already checked.
    Returns the definitions with all juxtapositions replaced by explicit (partial) calls."""
    types = TypeContext(type_definitions)
    for type_name, type_definition in type_definitions.items():
        try:
            for option in type_definition.options or []:
                types.check_exists(option)
            if type_definition.options is not None:
                check_options_are_distinguishable(type_name, type_definitions)
        except BehagolitError as e:
            e.locate(None, type_name)
            raise
    for name, definition in definitions.items():
        if isinstance(definition, PrimitiveFunction):
            types.check_exists(definition.type_sig)
    scope = global_scope((imported or {}) | definitions)
    return {name: resolve_definition(name, d, scope, types) for name, d in definitions.items()}


def check_expression(exp: Expression, definitions: Dict[str, Definition], type_definitions: TypeDefinitions,
                     imported: Optional[Dict[str, Definition]] = None) -> Typed:
    return resolve_expression(exp, global_scope((imported or {}) | definitions), TypeContext(type_definitions))
