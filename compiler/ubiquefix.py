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
from typing import Dict, List, Optional, Sequence

from .built_ins import built_in_types, BOOLEAN
from .errors import TypeCheckException, UbiquefixException, BehagolitError
from .expressions import Expression, Definition, Constant, CompoundFunction, PrimitiveFunction, Juxtaposition, \
    Parenthesized, Variable, PrimitiveExpression, Call, PartialCall, Section
from .type_checking import TypeAliases, is_compatible, join_types, derive_type
from .type_signatures import TypeSignature, TypeSignatureFunction, type_to_str, TypeSignatureAny

Scope = Dict[str, TypeSignature]

PIPE = "|>"


@dataclass(frozen=True)
class Typed:
    exp: Expression
    type_sig: TypeSignature
    # For error messages: the source code it came from,
    # and an explanation of a surprising type, e.g., why an expression is a function.
    source: Optional[str] = None
    note: Optional[str] = None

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
    def __init__(self, scope: Scope, type_aliases: TypeAliases) -> None:
        self.scope = scope
        self.type_aliases = type_aliases
        self.stack: List[Typed] = []
        self.head: Optional[Pending] = None
        self.piped: Optional[Typed] = None
        self.placeholders: List[Typed] = []
        self.section_operator: Optional[str] = None

    def resolve(self, atoms: Sequence[Expression]) -> Typed:
        if len(atoms) == 1 and not is_pipe(atoms[0]):
            return resolve_atom(atoms[0], self.scope, self.type_aliases)
        for atom in atoms:
            if is_pipe(atom):
                self.start_pipe(atoms)
                continue
            typed = resolve_atom(atom, self.scope, self.type_aliases)
            if self.piped is not None:
                self.continue_pipe(typed)
            elif self.head is not None:
                self.add_right_argument(typed)
            else:
                self.dispatch(typed)
        if self.piped is not None:
            raise UbiquefixException(f"`{PIPE}` needs a function on its right.")
        result = self.single_value(atoms)
        if not self.placeholders:
            return result
        params = [p.exp.name for p in self.placeholders if isinstance(p.exp, Variable)]
        missing = "its left argument" if len(params) == 1 else f"{len(params)} left arguments"
        return Typed(Section(params, result.exp),
                     TypeSignatureFunction([p.type_sig for p in self.placeholders], result.type_sig, len(params)),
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
                f"Are parentheses or an operator missing?")
        return self.stack.pop()

    def start_pipe(self, atoms: Sequence[Expression]) -> None:
        if self.piped is not None or (not self.stack and self.head is None):
            raise UbiquefixException(f"`{PIPE}` needs a value on its left.")
        self.piped = self.single_value(atoms)

    def continue_pipe(self, function: Typed) -> None:
        piped = self.piped
        assert piped is not None
        self.piped = None
        sig = function.type_sig
        if not isinstance(sig, TypeSignatureFunction):
            raise UbiquefixException(f"`{PIPE}` needs a function on its right, not `{function.shown()}`.")
        self.dispatch(Typed(function.exp, replace(sig, left_arity=0), function.source))
        assert self.head is not None
        self.head.source = [piped.shown(), PIPE, function.shown()]
        self.add_right_argument(piped, show=False)

    def check_argument(self, pending: Pending, arg: Typed, index: int) -> Typed:
        param_type = pending.function_type.params[index]
        if not is_compatible(self.type_aliases, arg.type_sig, param_type):
            raise TypeCheckException(with_note(
                f"`{describe(pending.function.exp)}` expects {type_to_str(param_type)} as argument {index + 1}, "
                f"but `{arg.shown()}` is {type_to_str(arg.type_sig)}", arg))
        return arg

    def dispatch(self, typed: Typed) -> None:
        sig = typed.type_sig
        if not isinstance(sig, TypeSignatureFunction):
            self.stack.append(typed)
            return
        pending = Pending(typed, [], [], [])
        k = sig.left_arity
        if k == 0 and pending.right_arity == 0:
            self.stack.append(typed)
            return
        taken = self.stack[len(self.stack) - min(k, len(self.stack)):]
        del self.stack[len(self.stack) - len(taken):]
        missing = [self.placeholder(param, typed) for param in sig.params[:k - len(taken)]]
        pending.left = [self.check_argument(pending, arg, i) for i, arg in enumerate(missing + taken)]
        pending.source = [arg.shown() for arg in taken] + [typed.shown()]
        if pending.right_arity == 0:
            self.finish(pending)
        else:
            self.head = pending

    def placeholder(self, param_type: TypeSignature, function: Typed) -> Typed:
        if self.section_operator is None:
            self.section_operator = describe(function.exp)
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
        call = Call(pending.function.exp, [arg.exp for arg in args])
        self.dispatch(Typed(call, self.result_type(pending.function, args), " ".join(pending.source)))

    def result_type(self, function: Typed, args: List[Typed]) -> TypeSignature:
        sig = function.type_sig
        assert isinstance(sig, TypeSignatureFunction)
        if isinstance(sig.return_type, TypeSignatureAny) and len(args) == 3:
            # ifElse: the result has the type of both branches
            joined = join_types(self.type_aliases, args[1].type_sig, args[2].type_sig)
            if joined is None:
                raise TypeCheckException(
                    f"The branches of ifElse have incompatible types: "
                    f"{type_to_str(args[1].type_sig)} and {type_to_str(args[2].type_sig)}.")
            return joined
        if isinstance(sig.params[0], TypeSignatureAny) and len(args) == 2 and sig.return_type == BOOLEAN:
            # equal and ==
            if not is_compatible(self.type_aliases, args[0].type_sig, args[1].type_sig):
                raise TypeCheckException(
                    f"Can not compare {type_to_str(args[0].type_sig)} with {type_to_str(args[1].type_sig)}.")
        return sig.return_type


def to_value(pending: Pending) -> Typed:
    """A head that did not get all its right arguments becomes a partially applied function value."""
    if not pending.left and not pending.right:
        return pending.function
    sig = pending.function_type
    operands: List[Optional[Expression]] = [arg.exp for arg in pending.left + pending.right]
    open_params = sig.params[len(operands):]
    operands += [None] * len(open_params)
    return Typed(PartialCall(pending.function.exp, operands), TypeSignatureFunction(open_params, sig.return_type),
                 " ".join(pending.source))


def is_pipe(atom: Expression) -> bool:
    return isinstance(atom, Variable) and atom.name == PIPE


def resolve_atom(atom: Expression, scope: Scope, type_aliases: TypeAliases) -> Typed:
    if isinstance(atom, PrimitiveExpression):
        return Typed(atom, derive_type(atom), describe(atom))
    if isinstance(atom, Variable):
        if atom.name not in scope:
            raise TypeCheckException(f"Unknown name `{atom.name}`.")
        return Typed(atom, scope[atom.name], atom.name)
    if isinstance(atom, Parenthesized):
        inner = resolve_expression(atom.inner, scope, type_aliases)
        if isinstance(atom.inner, Variable) and isinstance(inner.type_sig, TypeSignatureFunction):
            return Typed(inner.exp, replace(inner.type_sig, left_arity=0), describe(atom))
        return replace(inner, source=describe(atom))
    raise UbiquefixException(f"Unexpected atom: {atom}")


def resolve_expression(exp: Expression, scope: Scope, type_aliases: TypeAliases) -> Typed:
    atoms = exp.atoms if isinstance(exp, Juxtaposition) else [exp]
    return ExpressionResolver(scope, type_aliases).resolve(atoms)


def definition_type(definition: Definition) -> TypeSignature:
    assert isinstance(definition, (Constant, CompoundFunction, PrimitiveFunction))
    return definition.type_sig


def resolve_definition(name: str, definition: Definition, scope: Scope, type_aliases: TypeAliases) -> Definition:
    """Resolves the body of a definition (and its sub-definitions) and checks its type."""
    if isinstance(definition, PrimitiveFunction):
        return definition  # only from the standard library and structs, we have to trust it
    try:
        inner_scope = dict(scope)
        if isinstance(definition, CompoundFunction):
            inner_scope |= dict(zip(definition.parameters, definition.type_sig.params))
        inner_scope |= {sub_name: definition_type(sub) for sub_name, sub in definition.sub_definitions.items()}
        sub_definitions = {sub_name: resolve_definition(sub_name, sub, inner_scope, type_aliases)
                           for sub_name, sub in definition.sub_definitions.items()}
        if isinstance(definition, Constant):
            resolved = resolve_expression(definition.expression, inner_scope, type_aliases)
            expected = definition.type_sig
        else:
            assert isinstance(definition, CompoundFunction)
            resolved = resolve_expression(definition.body, inner_scope, type_aliases)
            expected = definition.type_sig.return_type
        if not is_compatible(type_aliases, resolved.type_sig, expected):
            raise TypeCheckException(with_note(
                f"`{name}` should be {type_to_str(expected)}, but `{resolved.shown()}` "
                f"is {type_to_str(resolved.type_sig)}", resolved))
    except BehagolitError as e:
        e.locate(definition.line or None, name)
        raise
    if isinstance(definition, Constant):
        return replace(definition, sub_definitions=sub_definitions, expression=resolved.exp)
    return replace(definition, sub_definitions=sub_definitions, body=resolved.exp)


def global_scope(definitions: Dict[str, Definition]) -> Scope:
    return built_in_types() | {name: definition_type(d) for name, d in definitions.items()}


def check_types(definitions: Dict[str, Definition], type_aliases: TypeAliases) -> Dict[str, Definition]:
    """Resolves the ubiquefix notation in all definitions and type checks them.
    Returns the definitions with all juxtapositions replaced by explicit (partial) calls."""
    scope = global_scope(definitions)
    return {name: resolve_definition(name, d, scope, type_aliases) for name, d in definitions.items()}


def check_expression(exp: Expression, definitions: Dict[str, Definition], type_aliases: TypeAliases) -> Typed:
    return resolve_expression(exp, global_scope(definitions), type_aliases)
