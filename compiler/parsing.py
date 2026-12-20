"""Turns tokens into definitions.

Expressions are only split into atoms here (see `Juxtaposition`). Which atom is applied to which is decided later,
by the ubiquefix resolution, because it depends on the shapes of the names.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Optional, Tuple, Type, TypeVar

from .built_ins import struct_constructor, struct_accessor, union_matcher
from .errors import ParseException
from .expressions import Expression, PrimitiveExpression, Variable, CompoundFunction, PrimitiveFunction, Constant, \
    Definition, Juxtaposition, Parenthesized
from .lexing import is_operator, Token, Name, Assignment, StringConstant, IntegerConstant, Semicolon, BoolConstant, \
    LeftParenthesis, RightParenthesis, Colon, Arrow, Comma, ColonEqual, NoneConstant, VerticalBar, ScopeOpen, \
    ScopeClose, Hole, LeftBracket, RightBracket, Bang
from .type_checking import TypeDefinition, TypeDefinitions
from .type_signatures import TypeSignaturePrimitive, TypeSignature, TypeSignatureFunction, TypeVariable, \
    KNOWN_EFFECTS, substitute

T = TypeVar("T", bound=Token)


@dataclass(frozen=True)
class StructField:
    name: str
    type_sig: TypeSignature


# Operator-like names with a fixed meaning in the syntax.
RESERVED_OPERATORS = {"|>"}


def is_type_variable(name: str) -> bool:
    return name[0].islower()


class Parser:
    def __init__(self, tokens: List[Token], known_types: Optional[TypeDefinitions] = None) -> None:
        self.tokens = tokens
        self.pos = 0
        # Types defined elsewhere (the prelude) that this program can use.
        self.known_types = known_types or {}

    # --- token helpers

    def peek(self, offset: int = 0) -> Token | None:
        idx = self.pos + offset
        return self.tokens[idx] if idx < len(self.tokens) else None

    def at(self, *token_types: Type[Token]) -> bool:
        return isinstance(self.peek(), token_types)

    def current_or_last(self) -> Token | None:
        return self.peek() or (self.tokens[-1] if self.tokens else None)

    def line(self) -> int | None:
        token = self.current_or_last()
        return token.line if token else None

    def error(self, message: str) -> ParseException:
        token = self.current_or_last()
        return ParseException(message, token.line if token else None, column=token.column if token else None)

    def next(self) -> Token:
        token = self.peek()
        if token is None:
            raise self.error("Unexpected end of input.")
        self.pos += 1
        return token

    def expect(self, token_type: Type[T], what: str) -> T:
        token = self.peek()
        if not isinstance(token, token_type):
            found = "the end of input" if token is None else describe_token(token)
            raise self.error(f"Expected {what}, but found {found}.")
        self.pos += 1
        return token

    def skip_semicolons(self) -> None:
        while self.at(Semicolon):
            self.pos += 1

    # --- grammar

    def type_sig(self) -> TypeSignature:
        """`Integer`, `List[a]`, a type variable `a`, or a function type like `(Integer, Boolean -> String)`.
        Commas between parameter types are optional. A `_` marks the position of the function
        among its parameters, e.g., `(Integer _ Integer -> Integer)` for an infix function."""
        if self.at(Name):
            name = self.expect(Name, "a type").value
            if is_type_variable(name):
                return TypeVariable(name)
            args: List[TypeSignature] = []
            if self.at(LeftBracket):
                self.next()
                args.append(self.type_sig())
                while self.at(Comma):
                    self.next()
                    args.append(self.type_sig())
                self.expect(RightBracket, "]")
            return TypeSignaturePrimitive(name, tuple(args))
        self.expect(LeftParenthesis, "a type")
        params: List[TypeSignature] = []
        left_arity = None
        while not self.at(Arrow):
            if self.at(Comma):
                self.next()
            elif self.at(Hole):
                if left_arity is not None:
                    raise self.error("Only one _ is allowed in a function type.")
                self.next()
                left_arity = len(params)
            else:
                params.append(self.type_sig())
        if not params:
            raise self.error("A function type needs at least one parameter.")
        self.expect(Arrow, "->")
        return_type = self.type_sig()
        effects = self.effects()
        self.expect(RightParenthesis, ") at the end of the function type")
        return TypeSignatureFunction(params, return_type, left_arity or 0, effects)

    def effects(self) -> FrozenSet[str]:
        """`! Output` after a return type."""
        if not self.at(Bang):
            return frozenset()
        self.next()
        effects = [self.expect(Name, "an effect").value]
        while self.at(Comma):
            self.next()
            effects.append(self.expect(Name, "an effect").value)
        for effect in effects:
            # Lowercase names are effect variables, like `e` in `forEach:None ! e xs:List[a] _ f:(a -> None ! e)`.
            if effect not in KNOWN_EFFECTS and not is_type_variable(effect):
                raise self.error(f"Unknown effect `{effect}`. Known effects: {', '.join(KNOWN_EFFECTS)}, "
                                 f"or a lowercase effect variable.")
        return frozenset(effects)

    def expression(self) -> Expression:
        """A sequence of atoms until the end of the line or a closing parenthesis."""
        atoms: List[Expression] = []
        while not self.at(RightParenthesis, Semicolon) and self.peek() is not None:
            token = self.next()
            position = (token.line, token.column) if token.line and token.column else None
            if isinstance(token, (StringConstant, IntegerConstant, BoolConstant)):
                atoms.append(PrimitiveExpression(token.value, position=position))
            elif isinstance(token, NoneConstant):
                atoms.append(PrimitiveExpression(None, position=position))
            elif isinstance(token, Name):
                atoms.append(Variable(token.value, position=position))
            elif isinstance(token, LeftParenthesis):
                atoms.append(Parenthesized(self.expression(), position=position))
                self.expect(RightParenthesis, ")")
            else:
                self.pos -= 1
                raise self.error(f"Unexpected {describe_token(token)} in expression.")
        if not atoms:
            raise self.error("Expected an expression.")
        return atoms[0] if len(atoms) == 1 else Juxtaposition(atoms)

    def typed_name(self) -> Tuple[str, TypeSignature]:
        name = self.expect(Name, "a name").value
        self.expect(Colon, f": and the type of `{name}`")
        return name, self.type_sig()

    def definition(self) -> Tuple[str, Definition]:
        """`name:Type param:Type ... = expression`, followed by indented sub-definitions."""
        line = self.line() or 0
        name, return_type = self.typed_name()
        effects = self.effects()
        params: List[str] = []
        param_types: List[TypeSignature] = []
        left_arity = None
        while not self.at(Assignment):
            if self.at(Hole):
                if left_arity is not None:
                    raise self.error(f"Only one _ is allowed in the definition of `{name}`.")
                self.next()
                left_arity = len(params)
            else:
                param_name, param_type = self.typed_name()
                params.append(param_name)
                param_types.append(param_type)
        self.expect(Assignment, "=")
        body = self.expression()
        sub_definitions = self.sub_definitions()
        if not params:
            if left_arity is not None:
                raise ParseException("A _ needs parameters.", line, name)
            if is_operator(name):
                raise ParseException(f"The operator `{name}` needs one parameter on each side, like `a:A _ b:B`.",
                                     line)
            return name, Constant(sub_definitions, body, return_type, line=line, effects=effects)
        sig = TypeSignatureFunction(param_types, return_type, left_arity or 0, effects)
        if name in RESERVED_OPERATORS:
            raise ParseException(f"`{name}` is reserved and can't be defined.", line)
        if is_operator(name) and (left_arity != 1 or len(params) != 2):
            raise ParseException(f"The operator `{name}` needs one parameter on each side, like `a:A _ b:B`.", line)
        for param in params:
            if is_operator(param):
                raise ParseException(f"A parameter can't be named like an operator: `{param}`.", line)
        return name, CompoundFunction(sub_definitions, sig, params, body, line=line)

    def sub_definitions(self) -> Dict[str, Definition]:
        if not (self.at(Semicolon) and isinstance(self.peek(1), ScopeOpen)):
            return {}
        self.pos += 2
        definitions: Dict[str, Definition] = {}
        self.skip_semicolons()
        while not self.at(ScopeClose):
            add_unique(definitions, *self.definition())
            self.skip_semicolons()
        self.expect(ScopeClose, "the end of the indented block")
        return definitions

    def struct(self) -> List[StructField]:
        """The part after `Name := struct`."""
        fields: List[StructField] = []
        while not self.at(Semicolon):
            fields.append(StructField(*self.typed_name()))
        return fields

    def union(self) -> List[TypeSignature]:
        """The part after `Name := union`."""
        options = [self.type_sig()]
        while self.at(VerticalBar):
            self.next()
            options.append(self.type_sig())
        return options

    def type_header(self) -> Tuple[str, List[str]]:
        """`Name` or `Name[a, b]` on the left of `:=`."""
        name = self.expect(Name, "a type name").value
        if is_type_variable(name):
            raise self.error(f"Type names start with an uppercase letter: `{name}`.")
        params: List[str] = []
        if self.at(LeftBracket):
            self.next()
            params.append(self.expect(Name, "a type variable").value)
            while self.at(Comma):
                self.next()
                params.append(self.expect(Name, "a type variable").value)
            self.expect(RightBracket, "]")
        self.expect(ColonEqual, ":=")
        return name, params

    def program(self) -> Tuple[Dict[str, Definition], TypeDefinitions]:
        definitions: Dict[str, Definition] = {}
        types: TypeDefinitions = {}
        union_lines: Dict[str, int] = {}
        self.skip_semicolons()
        while self.peek() is not None:
            if self.at(ScopeOpen):
                raise self.error("Unexpected indentation.")
            if isinstance(self.peek(1), (ColonEqual, LeftBracket)):
                line = self.line()
                name, params = self.type_header()
                if name in types:
                    raise ParseException(f"The type `{name}` is defined twice.", line)
                kind = self.expect(Name, "struct or union").value
                if kind == "struct":
                    fields = self.struct()
                    types[name] = TypeDefinition(params, fields=[(f.name, f.type_sig) for f in fields])
                    for definition_name, definition in struct_definitions(name, params, fields).items():
                        add_unique(definitions, definition_name, definition, line)
                elif kind == "union":
                    types[name] = TypeDefinition(params, self.union())
                    union_lines[name] = line or 0
                else:
                    raise ParseException(f"Expected struct or union, but found `{kind}`.", line)
            else:
                add_unique(definitions, *self.definition())
            self.skip_semicolons()
        all_types = self.known_types | types
        for name, line in union_lines.items():
            add_unique(definitions, f"{name}.match", union_match(name, all_types), line)
        return definitions, types


def describe_token(token: Token) -> str:
    if isinstance(token, Name):
        return f"`{token.value}`"
    if isinstance(token, (IntegerConstant, BoolConstant)):
        return f"`{str(token.value).lower()}`"
    if isinstance(token, StringConstant):
        return f'"{token.value}"'
    names = {Semicolon: "the end of the line", ScopeOpen: "an indentation", ScopeClose: "the end of a block",
             LeftParenthesis: "`(`", RightParenthesis: "`)`", LeftBracket: "`[`", RightBracket: "`]`",
             Comma: "`,`", Colon: "`:`", Assignment: "`=`",
             ColonEqual: "`:=`", Arrow: "`->`", VerticalBar: "`|`", Hole: "`_`", NoneConstant: "`none`", Bang: "`!`"}
    return names.get(type(token), type(token).__name__)


def add_unique(definitions: Dict[str, Definition], name: str, definition: Definition,
               line: int | None = None) -> None:
    if name in definitions:
        raise ParseException(f"`{name}` is defined twice.", line or definition.line or None)
    definitions[name] = definition


def struct_definitions(name: str, params: List[str], fields: List[StructField]) -> Dict[str, Definition]:
    """A struct `Foo` provides the constructor `Foo` and an accessor `Foo.field` for each field."""
    struct_type = TypeSignaturePrimitive(name, tuple(TypeVariable(p) for p in params))
    field_names = [f.name for f in fields]
    definitions: Dict[str, Definition] = {name: PrimitiveFunction(
        {}, TypeSignatureFunction([f.type_sig for f in fields], struct_type), field_names,
        struct_constructor(name, field_names), lazy=True)}
    for f in fields:
        definitions[f"{name}.{f.name}"] = PrimitiveFunction(
            {}, TypeSignatureFunction([struct_type], f.type_sig), ["the_struct"], struct_accessor(name, f.name))
    return definitions


def parse(tokens: List[Token], known_types: Optional[TypeDefinitions] = None) \
        -> Tuple[Dict[str, Definition], TypeDefinitions]:
    """Parses a whole program into definitions and type definitions (structs and unions).
    `known_types` are types defined elsewhere (the prelude) that the program can use."""
    return Parser(tokens, known_types).program()


def union_match(name: str, types: TypeDefinitions) -> Definition:
    """`U.match` for a union `U := union A | B ...`: `u U.match onA onB ...` gives the result of the branch of the
    option `u` is. A branch gets the content of the option: a struct's fields as parameters, or the value itself
    for other types. Options without content (`None`, structs without fields) take a plain value instead."""
    definition = types[name]
    assert definition.options is not None
    result = TypeVariable(next(r for r in ["r", "result", "r1", "r2"] if r not in definition.params))
    branch_types: List[TypeSignature] = []
    # The branches may have effects, and so has the match then.
    taken = set(definition.params) | {result.name}
    effect_variable = frozenset({next(e for e in ["e", "effects", "e1", "e2"] if e not in taken)})
    kinds: List[str] = []
    for option in definition.options:
        option_definition = types.get(option.name) if isinstance(option, TypeSignaturePrimitive) else None
        if option == TypeSignaturePrimitive("None") or (option_definition and option_definition.fields == []):
            branch_types.append(result)
            kinds.append("value")
        elif isinstance(option, TypeSignaturePrimitive) and option_definition and option_definition.fields:
            mapping = dict(zip(option_definition.params, option.args))
            branch_types.append(TypeSignatureFunction(
                [substitute(t, mapping) for _, t in option_definition.fields], result, effects=effect_variable))
            kinds.append("fields")
        else:
            branch_types.append(TypeSignatureFunction([option], result, effects=effect_variable))
            kinds.append("whole")
    union_type = TypeSignaturePrimitive(name, tuple(TypeVariable(p) for p in definition.params))
    sig = TypeSignatureFunction([union_type] + branch_types, result, 1, effect_variable)
    return PrimitiveFunction({}, sig, ["value"] + [f"on{i + 1}" for i in range(len(branch_types))],
                             union_matcher(name, definition.options, kinds, types), lazy=True)


def parse_type(tokens: List[Token]) -> Tuple[TypeSignature, int]:
    parser = Parser(tokens)
    return parser.type_sig(), parser.pos


def parse_expression(tokens: List[Token]) -> Expression:
    parser = Parser(tokens)
    expression = parser.expression()
    parser.skip_semicolons()
    if parser.peek() is not None:
        raise parser.error(f"Unexpected {describe_token(parser.tokens[parser.pos])}.")
    return expression
