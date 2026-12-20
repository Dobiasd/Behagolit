from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import partial
from typing import List, Dict, Tuple, Set

from .expressions import Expression, PrimitiveExpression, Variable, CompoundFunction, PrimitiveFunction, Constant, \
    Definition, Juxtaposition, Parenthesized
from .lexing import Token, Name, Assignment, StringConstant, IntegerConstant, Semicolon, BoolConstant, LeftParenthesis, \
    RightParenthesis, Colon, Arrow, Comma, ColonEqual, NoneConstant, VerticalBar, ScopeOpen, ScopeClose, Hole
from .type_signatures import TypeSignaturePrimitive, TypeSignature, TypeSignatureFunction, BuiltInPrimitiveType, \
    CustomPrimitiveType


@dataclass(frozen=True)
class StructField(TypeSignature):
    name: str
    type_sig: TypeSignature


@dataclass(frozen=True)
class Struct(TypeSignature):
    fields: List[StructField]


@dataclass(frozen=True)
class SumType(TypeSignature):
    options: List[TypeSignature]


def is_primitive_type_name(name: str) -> bool:
    return name in ["Integer", "String", "Boolean", "None"]


def primitive_type_signature_from_name(name: str) -> TypeSignaturePrimitive:
    return TypeSignaturePrimitive(
        BuiltInPrimitiveType[name.upper()] if is_primitive_type_name(name) else CustomPrimitiveType(name))


class ParseException(Exception):
    pass


def parse_type(tokens: List[Token]) -> Tuple[TypeSignature, int]:
    """Parses `Integer` or a function type like `(Integer, Boolean -> String)`.
    Commas between parameter types are optional. A `_` marks the position of the function
    among its parameters, e.g., `(Integer _ Integer -> Integer)` for an infix function."""
    idx = 0
    curr = tokens[idx]
    idx += 1
    if isinstance(curr, Name):
        return primitive_type_signature_from_name(curr.value), idx
    if isinstance(curr, LeftParenthesis):
        param_types: List[TypeSignature] = []
        left_arity = 0
        has_hole = False
        while not isinstance(tokens[idx], Arrow):
            if isinstance(tokens[idx], Comma):
                idx += 1
                continue
            if isinstance(tokens[idx], Hole):
                if has_hole:
                    raise ParseException("Only one _ allowed in a function type.")
                has_hole = True
                left_arity = len(param_types)
                idx += 1
                continue
            new_type, progress = parse_type(tokens[idx:])
            param_types.append(new_type)
            idx += progress
        if len(param_types) == 0:
            raise ParseException("A function type needs at least one parameter.")
        idx += 1
        return_type, progress = parse_type(tokens[idx:])
        idx += progress
        if not isinstance(tokens[idx], RightParenthesis):
            raise ParseException("Expected ) at the end of a function type.")
        idx += 1
        return TypeSignatureFunction(param_types, return_type, left_arity), idx
    raise ParseException(f"Unexpected token in type: {curr}")


def parse_expression(tokens: List[Token]) -> Tuple[Expression, int]:
    """Parses a sequence of atoms. Which atom is applied to which is decided later,
    by the ubiquefix resolution, because it depends on the shapes of the names."""
    idx = 0
    parts: List[Expression] = []
    while idx < len(tokens) and not isinstance(tokens[idx], (RightParenthesis, Semicolon)):
        curr = tokens[idx]
        idx += 1
        if isinstance(curr, (StringConstant, IntegerConstant, BoolConstant)):
            parts.append(PrimitiveExpression(curr.value))
        elif isinstance(curr, NoneConstant):
            parts.append(PrimitiveExpression(None))
        elif isinstance(curr, LeftParenthesis):
            exp, progress = parse_expression(tokens[idx:])
            idx += progress
            if idx >= len(tokens) or not isinstance(tokens[idx], RightParenthesis):
                raise ParseException("Missing closing parenthesis.")
            idx += 1
            parts.append(Parenthesized(exp))
        elif isinstance(curr, Name):
            parts.append(Variable(curr.value))
        else:
            raise ParseException(f"Unexpected token in expression: {curr}")
    if len(parts) == 0:
        raise ParseException("Empty expression.")
    if len(parts) == 1:
        return parts[0], idx
    return Juxtaposition(parts), idx


def parse_typed_name(tokens: List[Token]) -> Tuple[str, TypeSignature, int]:
    idx = 0
    curr = tokens[idx]
    assert isinstance(curr, Name)
    def_name = curr.value
    idx += 1
    assert isinstance(tokens[idx], Colon)
    idx += 1
    def_type, progress = parse_type(tokens[idx:])
    idx += progress
    return def_name, def_type, idx


def parse_definition(tokens: List[Token]) -> Tuple[str, Definition, int]:
    idx = 0
    def_name, def_type, progress = parse_typed_name(tokens[idx:])
    idx += progress
    params: List[str] = []
    param_types: List[TypeSignature] = []
    left_arity = 0
    has_hole = False
    while not isinstance(tokens[idx], Assignment):
        if isinstance(tokens[idx], Hole):
            if has_hole:
                raise ParseException(f"Only one _ allowed in the definition of {def_name}.")
            has_hole = True
            left_arity = len(params)
            idx += 1
            continue
        param_name, param_type, progress = parse_typed_name(tokens[idx:])
        params.append(param_name)
        param_types.append(param_type)
        idx += progress
    assert isinstance(tokens[idx], Assignment)
    idx += 1
    expression, progress = parse_expression(tokens[idx:])
    idx += progress

    sub_definitions: Dict[str, Definition] = {}
    if idx < len(tokens) - 1 and isinstance(tokens[idx], Semicolon) and isinstance(tokens[idx + 1], ScopeOpen):
        idx += 2
        while not isinstance(tokens[idx], ScopeClose):
            if isinstance(tokens[idx], Semicolon):
                idx += 1
                continue
            sub_def_name, sub_definition, progress = parse_definition(tokens[idx:])
            sub_definitions[sub_def_name] = sub_definition
            idx += progress
            while idx < len(tokens) and isinstance(tokens[idx], Semicolon):
                idx += 1
        assert isinstance(tokens[idx], ScopeClose)
        idx += 1

    if len(params) == 0:
        if has_hole:
            raise ParseException(f"{def_name} has a _ but no parameters.")
        return def_name, Constant(sub_definitions, expression, def_type), idx
    else:
        return def_name, CompoundFunction(sub_definitions, TypeSignatureFunction(param_types, def_type, left_arity),
                                          params, expression), idx


def parse_struct_definition(tokens: List[Token]) -> Tuple[str, Struct, int]:
    idx = 0
    curr = tokens[idx]
    assert isinstance(curr, Name)
    struct_name = curr.value
    idx += 1
    assert tokens[idx] == ColonEqual()
    idx += 1
    assert tokens[idx] == Name("struct")
    idx += 1
    fields: List[StructField] = []
    while idx < len(tokens) and not isinstance(tokens[idx], Semicolon):
        field_name, field_type, progress = parse_typed_name(tokens[idx:])
        idx += progress
        fields.append(StructField(field_name, field_type))
    return struct_name, Struct(fields), idx


def parse_union_definition(tokens: List[Token]) -> Tuple[str, SumType, int]:
    idx = 0
    curr = tokens[idx]
    assert isinstance(curr, Name)
    union_name = curr.value
    idx += 1
    assert tokens[idx] == ColonEqual()
    idx += 1
    assert tokens[idx] == Name("union")
    idx += 1
    options: List[TypeSignature] = []
    while idx < len(tokens) and not isinstance(tokens[idx], Semicolon):
        if len(options) > 0:
            assert isinstance(tokens[idx], VerticalBar)
            idx += 1
        option = tokens[idx]
        assert isinstance(option, Name)
        idx += 1
        options.append(primitive_type_signature_from_name(option.value))
    return union_name, SumType(options), idx


def with_sub_definitions(definition: Definition, sub_definitions: Dict[str, Definition]) -> Definition:
    if isinstance(definition, Constant):
        return Constant(sub_definitions, definition.expression, definition.type_sig)
    if isinstance(definition, CompoundFunction):
        return CompoundFunction(sub_definitions, definition.type_sig, definition.parameters, definition.body)
    assert False


def parse(tokens: List[Token]) -> Tuple[
    Dict[str, Definition], Dict[TypeSignaturePrimitive, Set[TypeSignaturePrimitive]]]:
    definitions: Dict[str, Definition] = {}
    structs: Dict[str, Struct] = {}
    unions: Dict[str, SumType] = {}

    idx = 0
    while isinstance(tokens[idx], Semicolon):
        idx += 1

    while idx < len(tokens):
        if tokens[idx + 1] == ColonEqual():
            if tokens[idx + 2] == Name("union"):
                union_name, union, progress = parse_union_definition(tokens[idx:])
                idx += progress
                unions[union_name] = union
            elif tokens[idx + 2] == Name("struct"):
                struct_name, struct, progress = parse_struct_definition(tokens[idx:])
                idx += progress
                structs[struct_name] = struct
            else:
                assert False
        else:
            def_name, definition, progress = parse_definition(tokens[idx:])
            idx += progress
            definitions[def_name] = definition
        while idx < len(tokens) and isinstance(tokens[idx], Semicolon):
            idx += 1
    for name, struct in structs.items():
        field_names = list(map(lambda f: f.name, struct.fields))
        field_types = list(map(lambda f: f.type_sig, struct.fields))
        definitions[name] = PrimitiveFunction(
            {},
            TypeSignatureFunction(field_types,
                                  primitive_type_signature_from_name(name)),
            field_names, partial(create_struct, field_names))
        for field in struct.fields:
            definitions[name + "." + field.name] = PrimitiveFunction(
                {},
                TypeSignatureFunction(
                    [primitive_type_signature_from_name(name)],
                    field.type_sig),
                ["the_struct"],
                partial(get_struct_field, field.name))
    type_aliases: Dict[TypeSignaturePrimitive, Set[TypeSignaturePrimitive]] = defaultdict(set)
    for name, union in unions.items():
        for option in union.options:
            assert isinstance(option, TypeSignaturePrimitive)
            type_aliases[TypeSignaturePrimitive(CustomPrimitiveType(name))].add(option)
    return definitions, type_aliases


def get_struct_field(field_name: str, struct: PrimitiveExpression) -> PrimitiveExpression:
    assert isinstance(struct.value, dict)
    ret = struct.value[field_name]
    assert isinstance(ret, PrimitiveExpression)
    return ret


def create_struct(field_names: List[str], *args: PrimitiveExpression) -> PrimitiveExpression:
    return PrimitiveExpression(dict(zip(field_names, list(args))))
