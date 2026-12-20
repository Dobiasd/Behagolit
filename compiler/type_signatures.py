"""Types. Names starting with an uppercase letter are types (`Integer`, `List[a]`),
names starting with a lowercase letter are type variables (`a`)."""

from __future__ import annotations

from abc import ABC
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Set, Tuple


@dataclass(frozen=True)
class TypeSignature(ABC):
    pass


@dataclass(frozen=True)
class TypeSignaturePrimitive(TypeSignature):
    """A named type, possibly with type arguments, e.g., `Integer` or `List[Integer]`."""
    name: str
    args: Tuple[TypeSignature, ...] = ()


@dataclass(frozen=True)
class TypeVariable(TypeSignature):
    """`a` in a declaration is rigid: inside its definition, it stands for any type.
    Each use of a generic definition gets fresh flexible variables, which the type checker binds."""
    name: str
    flexible: bool = False


@dataclass(frozen=True)
class TypeSignatureFunction(TypeSignature):
    params: List[TypeSignature]
    return_type: TypeSignature
    # Number of parameters taken from the left of the function name.
    # It describes how a name is applied (its "shape"), not what the function is,
    # so it does not take part in type equality.
    left_arity: int = field(default=0, compare=False)
    # Side effects that happen when the function is called, e.g. {"Output"}.
    # Lowercase names are effect variables (like type variables), flexible ones start with `?`.
    effects: FrozenSet[str] = frozenset()


BUILT_IN_TYPES = ["Integer", "String", "Boolean", "None"]

KNOWN_EFFECTS = ["Input", "Output"]


def is_effect_variable(effect: str) -> bool:
    return effect[0].islower()


def is_flexible_effect(effect: str) -> bool:
    return effect.startswith("?")


def effects_to_str(effects: FrozenSet[str]) -> str:
    shown = sorted(e for e in effects if not is_flexible_effect(e))
    return f" ! {', '.join(shown)}" if shown else ""


def type_to_str(sig: TypeSignature) -> str:
    if isinstance(sig, TypeSignaturePrimitive):
        return f"{sig.name}[{', '.join(map(type_to_str, sig.args))}]" if sig.args else sig.name
    if isinstance(sig, TypeVariable):
        return "?" if sig.flexible else sig.name
    if isinstance(sig, TypeSignatureFunction):
        params = [type_to_str(p) for p in sig.params]
        left, right = ", ".join(params[:sig.left_arity]), ", ".join(params[sig.left_arity:])
        shown = f"{left} _ {right}".strip() if sig.left_arity > 0 else right
        return f"({shown} -> {type_to_str(sig.return_type)}{effects_to_str(sig.effects)})"
    return str(sig)


def type_variables(sig: TypeSignature) -> Set[str]:
    """The names of the rigid type variables in a type."""
    if isinstance(sig, TypeVariable):
        return set() if sig.flexible else {sig.name}
    if isinstance(sig, TypeSignaturePrimitive):
        return set().union(*map(type_variables, sig.args))
    if isinstance(sig, TypeSignatureFunction):
        return set().union(type_variables(sig.return_type), *map(type_variables, sig.params),
                           {e for e in sig.effects if is_effect_variable(e)})
    return set()


def substitute(sig: TypeSignature, mapping: Dict[str, TypeSignature]) -> TypeSignature:
    """Replaces rigid type variables."""
    if isinstance(sig, TypeVariable):
        return sig if sig.flexible else mapping.get(sig.name, sig)
    if isinstance(sig, TypeSignaturePrimitive):
        return TypeSignaturePrimitive(sig.name, tuple(substitute(a, mapping) for a in sig.args))
    if isinstance(sig, TypeSignatureFunction):
        return TypeSignatureFunction([substitute(p, mapping) for p in sig.params],
                                     substitute(sig.return_type, mapping), sig.left_arity,
                                     frozenset(substitute_effect(e, mapping) for e in sig.effects))
    return sig


def substitute_effect(effect: str, mapping: Dict[str, TypeSignature]) -> str:
    """Effect variables are instantiated together with type variables: `e` becomes the name of the fresh `?N`."""
    replacement = mapping.get(effect)
    return replacement.name if isinstance(replacement, TypeVariable) else effect


def primitive_names(sig: TypeSignature) -> List[TypeSignaturePrimitive]:
    """All named types used in a type, e.g., to check that they exist."""
    if isinstance(sig, TypeSignaturePrimitive):
        return [sig] + [p for a in sig.args for p in primitive_names(a)]
    if isinstance(sig, TypeSignatureFunction):
        return [p for t in [*sig.params, sig.return_type] for p in primitive_names(t)]
    return []
