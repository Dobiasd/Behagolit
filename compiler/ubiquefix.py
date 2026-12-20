"""Ubiquefix resolution: turns juxtapositions like `xs map square sum` into explicit (partial) calls.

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
(e.g., results of calls). Afterward, every argument is type checked.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Sequence

from .built_ins import built_in_types, BOOLEAN
from .expressions import Expression, Definition, Constant, CompoundFunction, PrimitiveFunction, Juxtaposition, \
    Parenthesized, Variable, PrimitiveExpression, Call, PartialCall, Section
from .type_checking import TypeAliases, TypeCheckException, is_compatible, join_types, derive_type
from .type_signatures import TypeSignature, TypeSignatureFunction, type_to_str, TypeSignatureAny

Scope = Dict[str, TypeSignature]

PIPE = "|>"


class UbiquefixException(TypeCheckException):
    pass


@dataclass(frozen=True)
class Typed:
    exp: Expression
    type_sig: TypeSignature


@dataclass
class Pending:
    function: Typed
    left: List[Optional[Typed]]
    right: List[Typed]

    @property
    def function_type(self) -> TypeSignatureFunction:
        assert isinstance(self.function.type_sig, TypeSignatureFunction)
        return self.function.type_sig

    @property
    def right_arity(self) -> int:
        return len(self.function_type.params) - self.function_type.left_arity


def describe(exp: Expression) -> str:
    if isinstance(exp, Variable):
        return exp.name
    if isinstance(exp, PrimitiveExpression):
        return repr(exp.value)
    if isinstance(exp, Parenthesized):
        return f"({describe(exp.inner)})"
    if isinstance(exp, Juxtaposition):
        return " ".join(map(describe, exp.atoms))
    if isinstance(exp, Call):
        return f"[{describe(exp.operator)} {' '.join(map(describe, exp.operands))}]"
    if isinstance(exp, Section):
        return f"{{{' '.join(exp.parameters)} -> {describe(exp.body)}}}"
    if isinstance(exp, PartialCall):
        return f"[{describe(exp.operator)} {' '.join('?' if o is None else describe(o) for o in exp.operands)}]"
    return str(exp)


class ExpressionResolver:
    def __init__(self, scope: Scope, type_aliases: TypeAliases) -> None:
        self.scope = scope
        self.type_aliases = type_aliases
        self.stack: List[Typed] = []
        self.head: Optional[Pending] = None
        self.piped: Optional[Typed] = None
        self.placeholders: List[Typed] = []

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
        return Typed(Section(params, result.exp),
                     TypeSignatureFunction([p.type_sig for p in self.placeholders], result.type_sig,
                                           len(self.placeholders)))

    def single_value(self, atoms: Sequence[Expression]) -> Typed:
        if self.head is not None:
            self.close_head()
        if len(self.stack) != 1:
            raise UbiquefixException(
                f"Expression `{' '.join(map(describe, atoms))}` does not resolve to a single value, "
                f"but to {len(self.stack)}: {', '.join(describe(t.exp) for t in self.stack)}")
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
        if not isinstance(sig, TypeSignatureFunction) or not sig.params:
            raise UbiquefixException(f"`{PIPE}` needs a function on its right, not `{describe(function.exp)}`.")
        self.dispatch(Typed(function.exp, replace(sig, left_arity=0)))
        self.add_right_argument(piped)

    def placeholder(self, param_type: TypeSignature) -> Typed:
        # `#` can not appear in names written by the user, so the parameter never hides one of them.
        typed = Typed(Variable(f"#{len(self.placeholders) + 1}"), param_type)
        self.placeholders.append(typed)
        return typed

    def check_argument(self, function: Typed, arg: Typed, param_type: TypeSignature) -> Typed:
        if not is_compatible(self.type_aliases, arg.type_sig, param_type):
            raise TypeCheckException(
                f"Argument `{describe(arg.exp)}` of type {type_to_str(arg.type_sig)} "
                f"does not fit parameter of type {type_to_str(param_type)} of `{describe(function.exp)}`")
        return arg

    def dispatch(self, typed: Typed) -> None:
        sig = typed.type_sig
        if not isinstance(sig, TypeSignatureFunction):
            self.stack.append(typed)
            return
        k = sig.left_arity
        m = len(sig.params) - k
        if k == 0 and m == 0:
            self.stack.append(typed)
            return
        taken = min(k, len(self.stack))
        left: List[Optional[Typed]] = [None] * k
        for i in range(k - 1, k - 1 - taken, -1):
            left[i] = self.check_argument(typed, self.stack.pop(), sig.params[i])
        for i in range(k - taken):
            left[i] = self.placeholder(sig.params[i])
        pending = Pending(typed, left, [])
        if m == 0:
            self.finish(pending)
        else:
            self.head = pending

    def add_right_argument(self, arg: Typed) -> None:
        head = self.head
        assert head is not None
        param_type = head.function_type.params[head.function_type.left_arity + len(head.right)]
        head.right.append(self.check_argument(head.function, arg, param_type))
        if len(head.right) == head.right_arity:
            self.head = None
            self.finish(head)

    def close_head(self) -> None:
        head = self.head
        assert head is not None
        self.head = None
        self.stack.append(to_value(head))

    def finish(self, pending: Pending) -> None:
        if any(arg is None for arg in pending.left):
            self.stack.append(to_value(pending))
            return
        args = [arg for arg in pending.left if arg is not None] + pending.right
        call = Call(pending.function.exp, [arg.exp for arg in args])
        self.dispatch(Typed(call, self.result_type(pending.function, args)))

    def result_type(self, function: Typed, args: List[Typed]) -> TypeSignature:
        sig = function.type_sig
        assert isinstance(sig, TypeSignatureFunction)
        if isinstance(sig.return_type, TypeSignatureAny) and len(args) == 3:
            # ifElse: the result has the type of both branches
            joined = join_types(self.type_aliases, args[1].type_sig, args[2].type_sig)
            if joined is None:
                raise TypeCheckException(
                    f"The branches of ifElse have incompatible types: "
                    f"{type_to_str(args[1].type_sig)} and {type_to_str(args[2].type_sig)}")
            return joined
        if isinstance(sig.params[0], TypeSignatureAny) and len(args) == 2 and sig.return_type == BOOLEAN:
            # equal and ==
            if not (is_compatible(self.type_aliases, args[0].type_sig, args[1].type_sig)):
                raise TypeCheckException(
                    f"Can not compare {type_to_str(args[0].type_sig)} with {type_to_str(args[1].type_sig)}")
        return sig.return_type


def to_value(pending: Pending) -> Typed:
    """A head that did not get all its arguments becomes a (partially applied) function value."""
    sig = pending.function_type
    filled = len(pending.right) + sum(1 for arg in pending.left if arg is not None)
    if filled == 0:
        return pending.function
    operands: List[Optional[Expression]] = [None if arg is None else arg.exp for arg in pending.left]
    operands += [arg.exp for arg in pending.right]
    operands += [None] * (pending.right_arity - len(pending.right))
    open_params = [param for param, operand in zip(sig.params, operands) if operand is None]
    open_left = sum(1 for arg in pending.left if arg is None)
    return Typed(PartialCall(pending.function.exp, operands),
                 TypeSignatureFunction(open_params, sig.return_type, open_left))


def is_pipe(atom: Expression) -> bool:
    return isinstance(atom, Variable) and atom.name == PIPE


def resolve_atom(atom: Expression, scope: Scope, type_aliases: TypeAliases) -> Typed:
    if isinstance(atom, PrimitiveExpression):
        return Typed(atom, derive_type(atom))
    if isinstance(atom, Variable):
        if atom.name not in scope:
            raise TypeCheckException(f"Unknown name: {atom.name}")
        return Typed(atom, scope[atom.name])
    if isinstance(atom, Parenthesized):
        inner = resolve_expression(atom.inner, scope, type_aliases)
        if isinstance(atom.inner, Variable) and isinstance(inner.type_sig, TypeSignatureFunction):
            return Typed(inner.exp, replace(inner.type_sig, left_arity=0))
        return inner
    raise UbiquefixException(f"Unexpected atom: {atom}")


def resolve_expression(exp: Expression, scope: Scope, type_aliases: TypeAliases) -> Typed:
    atoms = exp.atoms if isinstance(exp, Juxtaposition) else [exp]
    return ExpressionResolver(scope, type_aliases).resolve(atoms)


def definition_type(definition: Definition) -> TypeSignature:
    assert isinstance(definition, (Constant, CompoundFunction, PrimitiveFunction))
    return definition.type_sig


def resolve_definition(name: str, definition: Definition, scope: Scope, type_aliases: TypeAliases) -> Definition:
    if isinstance(definition, PrimitiveFunction):
        return definition  # only from the standard library, we have to trust it
    inner_scope = dict(scope)
    if isinstance(definition, CompoundFunction):
        if len(definition.type_sig.params) != len(definition.parameters):
            raise TypeCheckException(f"Inconsistent number of parameters in {name}")
        inner_scope |= dict(zip(definition.parameters, definition.type_sig.params))
    inner_scope |= {sub_name: definition_type(sub) for sub_name, sub in definition.sub_definitions.items()}
    sub_definitions = {sub_name: resolve_definition(sub_name, sub, inner_scope, type_aliases)
                       for sub_name, sub in definition.sub_definitions.items()}
    if isinstance(definition, Constant):
        resolved = resolve_expression(definition.expression, inner_scope, type_aliases)
        expected = definition.type_sig
    elif isinstance(definition, CompoundFunction):
        resolved = resolve_expression(definition.body, inner_scope, type_aliases)
        expected = definition.type_sig.return_type
    else:
        raise TypeCheckException(f"Unknown definition: {definition}")
    if not is_compatible(type_aliases, resolved.type_sig, expected):
        raise TypeCheckException(
            f"{name} should be {type_to_str(expected)}, but `{describe(resolved.exp)}` "
            f"is {type_to_str(resolved.type_sig)}")
    if isinstance(definition, Constant):
        return Constant(sub_definitions, resolved.exp, definition.type_sig)
    return CompoundFunction(sub_definitions, definition.type_sig, definition.parameters, resolved.exp)


def global_scope(definitions: Dict[str, Definition]) -> Scope:
    return built_in_types() | {name: definition_type(d) for name, d in definitions.items()}


def check_types(definitions: Dict[str, Definition], type_aliases: TypeAliases) -> Dict[str, Definition]:
    """Resolves the ubiquefix notation in all definitions and type checks them.
    Returns the definitions with all juxtapositions replaced by explicit (partial) calls."""
    scope = global_scope(definitions)
    return {name: resolve_definition(name, d, scope, type_aliases) for name, d in definitions.items()}


def check_expression(exp: Expression, definitions: Dict[str, Definition], type_aliases: TypeAliases) -> Typed:
    return resolve_expression(exp, global_scope(definitions), type_aliases)


def transform_ubiquefix(definitions: Dict[str, Definition], type_aliases: TypeAliases) -> Dict[str, Definition]:
    return check_types(definitions, type_aliases)
