"""Type compatibility with generics: unification of type variables, plus unions.

A value of type `actual` fits where `expected` is wanted if
- both are the same type (type arguments are invariant),
- `actual` is an option of the union `expected` (e.g., `None` fits `List[Integer]`),
- `actual` is a union whose options all fit `expected`.
A union does not fit one of its options; `U.match` tells which option a value is.
Function types are compared with contravariant parameters, and a function without an effect fits where a function
with that effect is expected (not the other way around).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Optional, Set, Tuple

from .errors import TypeCheckException
from .expressions import PrimitiveExpression
from .type_signatures import is_flexible_effect, TypeSignatureFunction, TypeSignaturePrimitive, TypeSignature, TypeVariable, \
    type_to_str, substitute, BUILT_IN_TYPES, primitive_names


@dataclass(frozen=True)
class TypeDefinition:
    """A struct or a union (with `options`), maybe with type parameters, e.g., `List[a] := union None | Node[a]`."""
    params: List[str]
    options: Optional[List[TypeSignature]] = None
    # Only for structs: the names and types of the fields.
    fields: Optional[List[Tuple[str, TypeSignature]]] = None


TypeDefinitions = Dict[str, TypeDefinition]


class TypeContext:
    def __init__(self, type_definitions: TypeDefinitions) -> None:
        self.type_definitions = {name: TypeDefinition([]) for name in BUILT_IN_TYPES} | type_definitions
        self.bindings: Dict[str, TypeSignature] = {}
        # Flexible effect variables only grow: each one is bound to the effects passed in so far.
        self.effect_bindings: Dict[str, FrozenSet[str]] = {}
        self.counter = 0

    def snapshot(self) -> Tuple[Dict[str, TypeSignature], Dict[str, FrozenSet[str]]]:
        return dict(self.bindings), dict(self.effect_bindings)

    def restore(self, snapshot: Tuple[Dict[str, TypeSignature], Dict[str, FrozenSet[str]]]) -> None:
        self.bindings, self.effect_bindings = dict(snapshot[0]), dict(snapshot[1])

    def resolve_effects(self, effects: FrozenSet[str], keep_open: bool = False) -> FrozenSet[str]:
        """Replaces flexible effect variables by what they are bound to. Open ones (which may still grow)
        are kept only if `keep_open`."""
        result: Set[str] = set()
        for effect in effects:
            if is_flexible_effect(effect):
                result |= self.resolve_effects(self.effect_bindings.get(effect, frozenset()), keep_open)
                if keep_open:
                    result.add(effect)
            else:
                result.add(effect)
        return frozenset(result)

    def fits_effects(self, actual: FrozenSet[str], expected: FrozenSet[str]) -> bool:
        """`actual` effects are allowed where `expected` ones are, maybe by growing a flexible variable of `expected`."""
        missing = self.resolve_effects(actual) - self.resolve_effects(expected)
        if not missing:
            return True
        open_variables = sorted(e for e in self.resolve_effects(expected, keep_open=True) if is_flexible_effect(e))
        if not open_variables:
            return False
        variable = open_variables[0]
        self.effect_bindings[variable] = self.effect_bindings.get(variable, frozenset()) | missing
        return True

    def fresh(self) -> TypeVariable:
        self.counter += 1
        return TypeVariable(f"?{self.counter}", flexible=True)

    def instantiate(self, sig: TypeSignature, generic: frozenset[str]) -> TypeSignature:
        """Replaces the given type variables with fresh flexible ones."""
        return substitute(sig, {name: self.fresh() for name in generic}) if generic else sig

    def resolve(self, sig: TypeSignature) -> TypeSignature:
        """Follows the bindings of a flexible variable (only at the top level)."""
        while isinstance(sig, TypeVariable) and sig.flexible and sig.name in self.bindings:
            sig = self.bindings[sig.name]
        return sig

    def zonk(self, sig: TypeSignature) -> TypeSignature:
        """Applies all bindings, also nested ones."""
        sig = self.resolve(sig)
        if isinstance(sig, TypeSignaturePrimitive):
            return TypeSignaturePrimitive(sig.name, tuple(map(self.zonk, sig.args)))
        if isinstance(sig, TypeSignatureFunction):
            return TypeSignatureFunction(list(map(self.zonk, sig.params)), self.zonk(sig.return_type),
                                         sig.left_arity, self.resolve_effects(sig.effects))
        return sig

    def show(self, sig: TypeSignature) -> str:
        return type_to_str(self.zonk(sig))

    def check_exists(self, sig: TypeSignature) -> None:
        for named in primitive_names(sig):
            definition = self.type_definitions.get(named.name)
            if definition is None:
                raise TypeCheckException(f"Unknown type `{named.name}`.")
            if len(definition.params) != len(named.args):
                raise TypeCheckException(
                    f"`{named.name}` needs {len(definition.params)} type arguments, but got {len(named.args)}.")

    def options(self, sig: TypeSignaturePrimitive) -> Optional[List[TypeSignature]]:
        """The options of a union type, with its type arguments filled in. None if it's not a union."""
        definition = self.type_definitions.get(sig.name)
        if definition is None or definition.options is None:
            return None
        mapping = dict(zip(definition.params, sig.args))
        return [substitute(option, mapping) for option in definition.options]

    def fits(self, actual: TypeSignature, expected: TypeSignature) -> bool:
        """Checks (and binds flexible variables), undoing the bindings if it does not fit."""
        snapshot = self.snapshot()
        if self._fits(actual, expected):
            return True
        self.restore(snapshot)
        return False

    def occurs(self, var: TypeVariable, sig: TypeSignature) -> bool:
        sig = self.resolve(sig)
        if sig == var:
            return True
        if isinstance(sig, TypeSignaturePrimitive):
            return any(self.occurs(var, a) for a in sig.args)
        if isinstance(sig, TypeSignatureFunction):
            return any(self.occurs(var, t) for t in [*sig.params, sig.return_type])
        return False

    def bind(self, var: TypeVariable, sig: TypeSignature) -> bool:
        if self.occurs(var, sig):
            return False
        self.bindings[var.name] = sig
        return True

    def _fits(self, actual: TypeSignature, expected: TypeSignature) -> bool:
        actual, expected = self.resolve(actual), self.resolve(expected)
        if actual == expected:
            return True
        if isinstance(expected, TypeVariable) and expected.flexible:
            return self.bind(expected, actual)
        if isinstance(actual, TypeVariable) and actual.flexible:
            return self.bind(actual, expected)
        if isinstance(actual, TypeSignaturePrimitive) and isinstance(expected, TypeSignaturePrimitive):
            if actual.name == expected.name and len(actual.args) == len(expected.args):
                return all(self._fits(a, e) and self._fits(e, a) for a, e in zip(actual.args, expected.args))
            expected_options = self.options(expected)
            actual_options = self.options(actual)
            if expected_options is not None:
                if actual_options is not None:
                    return all(any(self.fits(a, e) for e in expected_options) for a in actual_options)
                return any(self.fits(actual, e) for e in expected_options)
            # A union does not fit one of its options. Use `U.match` to find out which option a value is.
            return False
        if isinstance(actual, TypeSignatureFunction) and isinstance(expected, TypeSignatureFunction):
            # Parameters first: they can bind effect variables that the effects are compared with.
            return len(actual.params) == len(expected.params) \
                and all(self._fits(e, a) for a, e in zip(actual.params, expected.params)) \
                and self._fits(actual.return_type, expected.return_type) \
                and self.fits_effects(actual.effects, expected.effects)
        return False

    def join(self, a: TypeSignature, b: TypeSignature) -> Optional[TypeSignature]:
        """A type that can hold values of both a and b, e.g., `List[Integer]` for `None` and `Node[Integer]`."""
        if self.fits(a, b):
            return b
        if self.fits(b, a):
            return a
        for name, definition in self.type_definitions.items():
            if definition.options is None:
                continue
            union = TypeSignaturePrimitive(name, tuple(self.fresh() for _ in definition.params))
            snapshot = self.snapshot()
            if self._fits(a, union) and self._fits(b, union):
                return union
            self.restore(snapshot)
        return None

    def widen(self, var: TypeSignature, actual: TypeSignature) -> bool:
        """If `var` is a flexible variable bound to a type that `actual` does not fit,
        rebind it to a type that holds both, e.g., for the two branches of `ifElse`.
        In a function type, it widens the return type, e.g., for the branches of `U.match`."""
        if isinstance(var, TypeSignatureFunction):
            actual = self.resolve(actual)
            if not isinstance(actual, TypeSignatureFunction) or len(actual.params) != len(var.params):
                return False
            snapshot = self.snapshot()
            if self.widen(var.return_type, actual.return_type) and self.fits(actual, var):
                return True
            self.restore(snapshot)
            return False
        if not (isinstance(var, TypeVariable) and var.flexible):
            return False
        while True:
            bound = self.bindings.get(var.name)
            if isinstance(bound, TypeVariable) and bound.flexible and bound.name in self.bindings:
                var = bound
            else:
                break
        if bound is None:
            return False
        joined = self.join(bound, actual)
        if joined is None or self.occurs(var, joined):
            return False
        self.bindings[var.name] = joined
        return True


def derive_type(exp: PrimitiveExpression) -> TypeSignaturePrimitive:
    if exp.value is None:
        return TypeSignaturePrimitive("None")
    if isinstance(exp.value, bool):
        return TypeSignaturePrimitive("Boolean")
    if isinstance(exp.value, int):
        return TypeSignaturePrimitive("Integer")
    if isinstance(exp.value, str):
        return TypeSignaturePrimitive("String")
    raise TypeCheckException(f"Can not derive type of {exp}")
