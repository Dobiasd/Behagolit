"""Turns tokens into definitions.

Parsing happens in two passes. The first one reads the headers of all definitions (names, parameters, types), so
the shape of every name is known. The second one parses the bodies with these shapes (see `ExpressionParser`).
Types are not needed for that: which function is applied to which value is decided by the syntax alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, FrozenSet, List, Optional, Tuple, Type as PyType, TypeVar

from .errors import ParseException
from .lexing import is_operator, operator_precedence, Token, Name, Assignment, StringConstant, IntegerConstant, \
    LineEnd, BoolConstant, LeftParenthesis, RightParenthesis, Colon, Arrow, Comma, ColonEqual, NoneConstant, \
    VerticalBar, ScopeOpen, ScopeClose, Hole, LeftBracket, RightBracket, Bang, Backslash, Pipe, Else, Is, \
    LineStep, Sequence as SequenceToken
from .syntax import Type, TypeName, TypeVariable, FunctionType, Expression, Literal, Variable, Call, Lambda, \
    Sequence, Let, Guard, Pattern, ConstructorPattern, LiteralPattern, PatternField, WILDCARD, pattern_names, \
    Parameter, Definition, Constructor, TypeDefinition, TypeDefinitions, Shape, VALUE, \
    KNOWN_EFFECTS, SECTION_PARAMETER, function_type

T = TypeVar("T", bound=Token)


def is_lowercase(name: str) -> bool:
    return name[0].islower()


class Scope:
    """The shapes of the names that can be used in an expression."""

    def __init__(self, shapes: Dict[str, Shape], parent: Optional[Scope] = None) -> None:
        self.shapes = shapes
        self.parent = parent

    def lookup(self, name: str) -> Optional[Shape]:
        scope: Optional[Scope] = self
        while scope is not None:
            if name in scope.shapes:
                return scope.shapes[name]
            scope = scope.parent
        return None


def shape_of(definitions: Dict[str, Definition]) -> Dict[str, Shape]:
    return {name: definition.shape for name, definition in definitions.items()}


class TokenReader:
    def __init__(self, tokens: List[Token], lines: List[str]) -> None:
        self.tokens = tokens
        self.lines = lines
        self.pos = 0

    def peek(self, offset: int = 0) -> Optional[Token]:
        idx = self.pos + offset
        return self.tokens[idx] if idx < len(self.tokens) else None

    def at(self, *token_types: PyType[Token]) -> bool:
        return isinstance(self.peek(), token_types)

    def current_or_last(self) -> Optional[Token]:
        return self.peek() or (self.tokens[-1] if self.tokens else None)

    def error(self, message: str, token: Optional[Token] = None) -> ParseException:
        token = token or self.current_or_last()
        return ParseException(message, token.line if token else None, column=token.column if token else None)

    def next(self) -> Token:
        token = self.peek()
        if token is None:
            raise self.error("Unexpected end of the line.")
        self.pos += 1
        return token

    def expect(self, token_type: PyType[T], what: str) -> T:
        token = self.peek()
        if not isinstance(token, token_type):
            found = "the end of the line" if token is None else describe_token(token)
            raise self.error(f"Expected {what}, but found {found}.")
        self.pos += 1
        return token

    def source(self, start: int) -> str:
        """The source code from the token at `start` up to the current token."""
        first, last = self.tokens[start], self.tokens[self.pos - 1]
        if not first.line or not last.line:
            return ""
        if first.line == last.line:
            return self.lines[first.line - 1][first.column - 1:last.end - 1]
        # An expression that goes on over several lines (see `continuation`).
        parts = [self.lines[first.line - 1][first.column - 1:]]
        parts += self.lines[first.line:last.line - 1]
        parts.append(self.lines[last.line - 1][:last.end - 1])
        return " ".join(" ".join(part.split()) for part in parts if part.strip())

    def position(self, start: int) -> Tuple[int, int]:
        return self.tokens[start].line, self.tokens[start].column

    # --- types

    def type(self) -> Type:
        return self.type_with_shape()[0]

    def type_with_shape(self) -> Tuple[Type, Shape]:
        """`Integer`, `List[a]`, a type variable `a`, or a function type like `(Integer, Boolean -> String ! Output)`.
        A `_` marks the position of the function among its parameters, e.g., `(Integer _ Integer -> Integer)` for an
        infix function. That's the shape a parameter of this type gets."""
        if self.at(Name):
            name = self.expect(Name, "a type").value
            if is_lowercase(name):
                return TypeVariable(name), VALUE
            args: List[Type] = []
            if self.at(LeftBracket):
                self.next()
                args.append(self.type())
                while self.at(Comma):
                    self.next()
                    args.append(self.type())
                self.expect(RightBracket, "]")
            return TypeName(name, tuple(args)), VALUE
        self.expect(LeftParenthesis, "a type")
        params: List[Type] = []
        hole: Optional[int] = None
        while not self.at(Arrow):
            if self.at(Comma):
                self.next()
            elif self.at(Hole):
                if hole is not None:
                    raise self.error("Only one _ is allowed in a function type.")
                hole = len(params)
                self.next()
            else:
                params.append(self.type())
        if not params:
            raise self.error("A function type needs at least one parameter.")
        if hole is not None and hole > 1:
            raise self.error("Only one parameter can be on the left of the _.")
        self.expect(Arrow, "->")
        result = self.type()
        effects = self.effects()
        self.expect(RightParenthesis, ") at the end of the function type")
        left = 1 if hole == 1 else 0
        return function_type(params, result, effects), Shape(left, len(params) - left)

    def effects(self) -> FrozenSet[str]:
        """`! Output` after a result type."""
        if not self.at(Bang):
            return frozenset()
        self.next()
        effects = [self.expect(Name, "an effect").value]
        while self.at(Comma):
            self.next()
            effects.append(self.expect(Name, "an effect").value)
        for effect in effects:
            # Lowercase names are effect variables, like `e` in `forEach:None ! e xs:List[a] _ f:(a -> None ! e)`.
            if effect not in KNOWN_EFFECTS and not is_lowercase(effect):
                raise self.error(f"Unknown effect `{effect}`. Known effects: {', '.join(KNOWN_EFFECTS)}, "
                                 f"or a lowercase effect variable.")
        return frozenset(effects)

    def typed_name(self) -> Tuple[str, Type, Shape]:
        name = self.expect(Name, "a name").value
        self.expect(Colon, f": and the type of `{name}`")
        return name, *self.type_with_shape()


class ExpressionParser(TokenReader):
    """Parses an expression (a sequence of tokens without line ends) with the shapes of the names in scope.

    Named functions take their arguments as single atoms; operators (names made of symbols) take expressions as their
    right operand, up to the next operator that does not bind tighter. See Ubiquefix.md for the rules.
    """

    def __init__(self, tokens: List[Token], lines: List[str], carried: Optional[Expression] = None) -> None:
        super().__init__(tokens, lines)
        # The expression of the previous line, if this line continues it.
        self.carried = carried
        # The positions of the `->`s whose values are blocks of lines, innermost last. `None` for a value after `->`
        # on the same line: the end of the line ends it.
        self.blocks: List[Optional[Tuple[int, int]]] = []

    def source(self, start: int) -> str:
        text = super().source(start)
        return f"{self.carried.source} {text}" if start == 0 and self.carried is not None else text

    def at_end(self) -> bool:
        """`|` ends the case of a guard (and everything in it), `->` (or `is`) ends its condition."""
        return self.peek() is None or self.at(RightParenthesis, RightBracket, Comma, VerticalBar, Arrow, Is)

    def finish(self) -> None:
        if self.peek() is not None:
            if self.at(VerticalBar):
                raise self.error("Unexpected `|`. A guard ends with its `| else -> ...` case, and it starts an "
                                 "expression: as an argument, it needs parentheses.")
            raise self.error(f"Unexpected {describe_token(self.tokens[self.pos])}.")

    def full_expression(self, scope: Scope) -> Expression:
        """The body of a lambda, or the content of parentheses. If it starts with a name that is missing its left
        argument, it's a section: a function of that argument."""
        start = self.pos
        section = [False]
        result = self.sequence(scope, section)
        return wrap_section(result, section[0], self.position(start), self.source(start))

    def sequence(self, scope: Scope, section: Optional[List[bool]]) -> Expression:
        """Steps separated by `;`."""
        steps, _ = self.steps(scope, section)
        return fold_steps(steps)

    def steps(self, scope: Scope, section: Optional[List[bool]], left: Optional[Expression] = None) \
            -> Tuple[List[Step], Scope]:
        """Steps separated by `;`, and the scope after them, with the names they bind (`name = value`).
        If `left` is given, the first step continues it."""
        steps: List[Step] = []
        while True:
            if left is None and self.at(Name) and isinstance(self.peek(1), Assignment):
                token = self.next()
                assert isinstance(token, Name)
                self.next()
                check_parameter_name(token.value, lambda message: self.error(message, token), kind="Names of steps")
                if self.at_end() and not self.at(VerticalBar):
                    raise self.error(f"Expected a value for `{token.value}` after `=`.")
                value = self.expression(0, scope, None)
                steps.append(Step(value, token.value, (token.line, token.column)))
                scope = Scope({token.value: VALUE}, scope)
            else:
                steps.append(Step(self.expression(0, scope, section if not steps else None, left)))
            left = None
            if not self.at(SequenceToken) or self.at_line_of_other_block():
                return steps, scope
            separator = self.next()
            if self.at_end() and not self.at(VerticalBar):
                raise self.error("Expected an expression after `;`.")
            if isinstance(separator, LineStep) and self.continues(scope):
                # A line of a block that continues the line before (like in a body).
                last = steps.pop()
                left = last.expression
                continued, scope = self.steps(scope, None, left)
                continued[0] = Step(continued[0].expression, last.name, last.position)
                return steps + continued, scope

    def at_line_of_other_block(self) -> bool:
        """The end of a line of a block that the current expression is part of (but is not the block itself) ends
        that expression, like the end of a line of a body."""
        token = self.peek()
        return isinstance(token, LineStep) and (not self.blocks or token.block != self.blocks[-1])

    def block_value(self, arrow: Token, scope: Scope) -> Expression:
        """The value after `->`. If it starts on the next line, it's a block: its lines are steps."""
        token = self.peek()
        self.blocks.append(None if token is None or token.line == arrow.line else (arrow.line, arrow.column))
        try:
            return self.full_expression(scope)
        finally:
            self.blocks.pop()

    def continues(self, scope: Scope) -> bool:
        """Whether a line starts with a name that is missing its left argument, or with `|>`."""
        token = self.peek()
        if isinstance(token, Pipe):
            return True
        if not isinstance(token, Name) or isinstance(self.peek(1), Assignment):
            return False
        shape = scope.lookup(token.value)
        if shape is None or shape.left != 1:
            return False
        after = self.peek(1)
        if shape.right == 0 and starts_atom(after, scope):
            # Like `intToStr n`: written in front of its argument, as if it were prefix.
            assert after is not None
            argument = after.value if isinstance(after, Name) else None
            hint = f"write `{argument} {token.value}`" if argument is not None else \
                f"write its argument in front of it, like `x {token.value}`"
            raise self.error(f"`{token.value}` takes its argument from its left, so a line that starts with it "
                             f"continues the line before it. To apply it to what follows, {hint}.", token)
        return True

    def expression(self, min_level: int, scope: Scope, section: Optional[List[bool]],
                   left: Optional[Expression] = None) -> Expression:
        """Operators with a level of at most `min_level` end the expression (they belong to an outer one).
        If `left` is given, the expression continues it."""
        start = self.pos
        if left is None:
            left = self.nud(scope, section)
        while not self.at_end() and not self.at(SequenceToken):
            token = self.peek()
            if isinstance(token, Pipe):
                if min_level > 0:
                    break
                self.next()
                left = self.pipe(left, scope, start)
            elif isinstance(token, Name) and is_operator(token.value):
                level = operator_precedence(token.value)
                assert level is not None
                if level <= min_level:
                    break
                self.lookup(token, scope)
                self.next()
                operator = Variable(token.value, position=(token.line, token.column), source=token.value)
                if self.at_end() or self.at(SequenceToken, Pipe):
                    left = self.call(operator, [left], start)  # `(10 -)`: a partial application
                else:
                    left = self.call(operator, [left, self.expression(level, scope, None)], start)
            elif isinstance(token, Name) and self.lookup(token, scope).left == 1:
                self.next()
                function = Variable(token.value, position=(token.line, token.column), source=token.value)
                left = self.call(function, [left, *self.atoms(self.lookup(token, scope).right, scope)], start)
            else:
                argument_start = self.pos
                argument, is_section = self.atom(scope)
                if is_section:
                    left = Call(argument, (left,), position=self.position(argument_start), source=self.source(start))
                else:
                    left = self.call(left, [argument], start)
        return left

    def nud(self, scope: Scope, section: Optional[List[bool]]) -> Expression:
        """The start of an expression."""
        start = self.pos
        token = self.peek()
        if isinstance(token, VerticalBar):
            return self.guard(scope)
        if token is None or self.at_end() or self.at(SequenceToken, Pipe):
            raise self.error("Expected an expression.")
        if isinstance(token, Name):
            shape = self.lookup(token, scope)
            if shape.left == 1:
                if section is None:
                    raise self.error(f"`{token.value}` is missing its left argument.")
                section[0] = True
                return Variable(SECTION_PARAMETER, position=(token.line, token.column), source=SECTION_PARAMETER)
            self.next()
            function = Variable(token.value, position=(token.line, token.column), source=token.value)
            args = self.atoms(shape.right, scope)
            return self.call(function, args, start) if args else function
        return self.atom(scope)[0]

    def atom(self, scope: Scope) -> Tuple[Expression, bool]:
        """A literal, a name (whatever its shape), a lambda, or an expression in parentheses.
        Also tells if it's a section in parentheses."""
        start = self.pos
        token = self.next()
        position = (token.line, token.column)
        if isinstance(token, (StringConstant, IntegerConstant, BoolConstant)):
            return Literal(token.value, position=position, source=self.source(start)), False
        if isinstance(token, NoneConstant):
            return Literal(None, position=position, source="none"), False
        if isinstance(token, Name):
            self.lookup(token, scope)
            return Variable(token.value, position=position, source=token.value), False
        if isinstance(token, LeftParenthesis):
            if isinstance(self.peek(), Name) and isinstance(self.peek(1), RightParenthesis):
                # `(+)` is the function `+` itself, whatever its shape.
                name = self.next()
                assert isinstance(name, Name)
                self.lookup(name, scope)
                self.next()
                return Variable(name.value, position=(name.line, name.column), source=self.source(start)), False
            content = self.full_expression(scope)
            self.expect(RightParenthesis, ")")
            is_section = isinstance(content, Lambda) and content.params[0].name == SECTION_PARAMETER \
                and not isinstance(self.tokens[start + 1], Backslash)
            return content, is_section
        if isinstance(token, Backslash):
            return self.lambda_(scope, start), False
        if isinstance(token, LeftBracket):
            return self.list_literal(scope, start), False
        self.pos -= 1
        raise self.error(f"Unexpected {describe_token(token)}.")

    def guard(self, scope: Scope) -> Expression:
        """`| condition -> value | ... | else -> value`. It ends with its `else` case, whose value extends as far as
        possible, like the body of a lambda. A `|` ends the value of a case, so guards can be nested."""
        start = self.pos
        cases: List[Tuple[Expression, Expression]] = []
        while True:
            if not self.at(VerticalBar):
                raise self.error("Expected `| else -> ...` as the last case of the guard.")
            self.next()
            if self.at(Else):
                self.next()
                arrow = self.expect(Arrow, "-> after `else`")
                otherwise = self.case_value(arrow, scope)
                return Guard(tuple(cases), otherwise, position=self.position(start), source=self.source(start))
            if self.at_end():
                raise self.error("Expected a condition after `|`.")
            condition_start = self.pos
            condition = self.expression(0, scope, None)
            if self.at(SequenceToken):
                raise self.error("Unexpected `;` in the condition of a guard.")
            case_scope = scope
            if self.at(Is):
                condition, case_scope = self.pattern(condition, scope, condition_start)
            arrow = self.expect(Arrow, "-> after the condition")
            cases.append((condition, self.case_value(arrow, case_scope)))

    def pattern(self, subject: Expression, scope: Scope, start: int) -> Tuple[Expression, Scope]:
        """`subject is Constructor field1 field2`: the names in the pattern are for the value of the case."""
        self.next()
        if self.at(LeftBracket):
            constructor_pattern = self.list_pattern(scope, [])
        elif self.at_constructor():
            constructor_pattern = self.constructor_pattern(scope, [], with_fields=True)
        else:
            raise self.error("Expected the name of a constructor after `is`, like `| xs is Node x rest -> ...`.")
        names = pattern_names(constructor_pattern)
        pattern = Pattern(subject, constructor_pattern, position=constructor_pattern.position,
                          source=self.source(start))
        return pattern, Scope({name: VALUE for name in names}, scope) if names else scope

    def at_constructor(self) -> bool:
        token = self.peek()
        return isinstance(token, Name) and token.value[:1].isupper()

    def constructor_pattern(self, scope: Scope, names: List[str], with_fields: bool) -> ConstructorPattern:
        """`Constructor field1 field2`; inside another pattern, a constructor with fields is in parentheses."""
        start = self.pos
        token = self.next()
        assert isinstance(token, Name)
        self.lookup(token, scope)  # It must be in scope (not, e.g., from a module that wasn't imported).
        fields: List[PatternField] = []
        while with_fields and not self.at_end():
            fields.append(self.pattern_field(scope, names))
        return ConstructorPattern(token.value, tuple(fields), (token.line, token.column), self.source(start))

    def pattern_field(self, scope: Scope, names: List[str]) -> PatternField:
        token = self.peek()
        if isinstance(token, Hole):
            self.next()
            return WILDCARD
        if isinstance(token, (StringConstant, IntegerConstant, BoolConstant)):
            self.next()
            return LiteralPattern(token.value, (token.line, token.column))
        if isinstance(token, LeftParenthesis):
            self.next()
            if not self.at_constructor():
                raise self.error("Expected the name of a constructor in the parentheses of a pattern, like "
                                 "`(Node x rest)`.")
            inner = self.constructor_pattern(scope, names, with_fields=True)
            self.expect(RightParenthesis, ")")
            return inner
        if isinstance(token, LeftBracket):
            return self.list_pattern(scope, names)
        if self.at_constructor():
            return self.constructor_pattern(scope, names, with_fields=False)
        if isinstance(token, Name):
            self.next()
            check_parameter_name(token.value, lambda message: self.error(message, token), kind="Names in patterns")
            if token.value in names:
                raise self.error(f"`{token.value}` is used twice in the pattern.", token)
            names.append(token.value)
            return token.value
        raise self.error(f"Expected a name, `_`, a literal, a constructor or `->` in the pattern, but found "
                         f"{describe_token(token) if token is not None else 'the end of the line'}.")

    def list_pattern(self, scope: Scope, names: List[str]) -> ConstructorPattern:
        """`[a, b]` matches a list of exactly two elements; it is `(Node a (Node b Empty))`."""
        bracket = self.next()
        position = (bracket.line, bracket.column)
        start = self.pos - 1
        elements: List[PatternField] = []
        while not self.at(RightBracket):
            if elements:
                self.expect(Comma, ", or ]")
                if self.at(RightBracket):
                    break  # a comma after the last element
            if self.at_constructor():
                elements.append(self.constructor_pattern(scope, names, with_fields=True))
            else:
                elements.append(self.pattern_field(scope, names))
        self.next()
        source = self.source(start)
        result = ConstructorPattern("Empty", (), position, source)
        for element in reversed(elements):
            result = ConstructorPattern("Node", (element, result), position, source)
        return result

    def case_value(self, arrow: Token, scope: Scope) -> Expression:
        if self.at_end() and not self.at(VerticalBar):
            raise self.error("Expected a value after `->`.")
        return self.block_value(arrow, scope)

    def list_literal(self, scope: Scope, start: int) -> Expression:
        """`[a, b, c]` is `Node a (Node b (Node c Empty))`."""
        elements: List[Expression] = []
        while not self.at(RightBracket):
            if self.peek() is None:
                raise self.error("Expected ] at the end of the list.")
            if elements:
                self.expect(Comma, ", or ]")
                if self.at(RightBracket):
                    break  # a comma after the last element
            elements.append(self.full_expression(scope))
        end = self.expect(RightBracket, "]")
        source = self.source(start)
        empty_position = self.position(start) if not elements else (end.line, end.column)
        result: Expression = Variable("Empty", position=empty_position, source="[]")
        for index in reversed(range(len(elements))):
            element = elements[index]
            rest = ", ".join(e.source for e in elements[index:])
            # The source `[` tells the type checker that it's a list literal, for its error messages.
            position = self.position(start) if index == 0 else element.position
            result = Call(Variable("Node", position=element.position, source="["), (element, result),
                          position=position, source=source if index == 0 else f"[{rest}]")
        return result

    def atoms(self, count: int, scope: Scope) -> List[Expression]:
        """Up to `count` arguments of a named function. Fewer at the end give a partial application."""
        args: List[Expression] = []
        while len(args) < count and not self.at_end() and not self.at(SequenceToken, Pipe):
            args.append(self.atom(scope)[0])
        return args

    def lambda_(self, scope: Scope, start: int) -> Expression:
        """`\\x y -> body`. The body extends as far as possible: to the closing parenthesis or the end of the line."""
        params: List[Parameter] = []
        shapes: Dict[str, Shape] = {}
        while not self.at(Arrow):
            token = self.expect(Name, "a parameter or ->")
            param_type: Optional[Type] = None
            param_shape = VALUE
            if self.at(Colon):
                self.next()
                param_type, param_shape = self.type_with_shape()
            check_parameter_name(token.value, lambda message: self.error(message, token), param_shape)
            shapes[token.value] = param_shape
            params.append(Parameter(token.value, param_type, param_shape, position=(token.line, token.column)))
        if not params:
            raise self.error("A lambda needs at least one parameter.")
        arrow = self.expect(Arrow, "->")
        if self.at_end() and not self.at(VerticalBar):
            raise self.error("Expected the body of the lambda.")
        body = self.block_value(arrow, Scope(shapes, scope))
        return Lambda(tuple(params), body, position=self.position(start), source=self.source(start))

    def pipe(self, value: Expression, scope: Scope, start: int) -> Expression:
        """`x |> f a b` is `f x a b`: `x` is the first argument of `f`, whatever its shape."""
        token = self.peek()
        if self.at_end() or self.at(SequenceToken, Pipe):
            raise self.error("Expected a function after `|>`.")
        if isinstance(token, Name):
            self.next()
            shape = self.lookup(token, scope)
            function = Variable(token.value, position=(token.line, token.column), source=token.value)
            args = self.atoms(max(shape.left + shape.right - 1, 0), scope)
            return self.call(function, [value, *args], start)
        atom, _ = self.atom(scope)
        return self.call(atom, [value], start)

    def call(self, function: Expression, args: List[Expression], start: int) -> Expression:
        # A call starts where its first part starts, e.g., at `xs` in `xs map f`.
        positions = [p for p in [function.position] + [a.position for a in args] if p is not None]
        position = min(positions) if positions else None
        # `(f a) b` is the same as `f a b`, because functions are curried.
        if isinstance(function, Call):
            return Call(function.function, (*function.args, *args), position=position, source=self.source(start))
        return Call(function, tuple(args), position=position, source=self.source(start))

    def lookup(self, token: Name, scope: Scope) -> Shape:
        shape = scope.lookup(token.value)
        if shape is None:
            raise self.error(f"Unknown name `{token.value}`.", token)
        return shape


def check_parameter_name(name: str, error: Callable[[str], ParseException], shape: Optional[Shape] = None,
                         kind: str = "Parameter names") -> None:
    """Parameters and the names of steps (`name = value`) are lowercase. A parameter can be an operator if its type
    has the shape of one, like `<>:(Integer _ Integer -> Integer)`."""
    if is_operator(name):
        if kind != "Parameter names":
            raise error(f"{kind} can't be operators: `{name}`.")
        if shape != Shape(1, 1):
            raise error(f"`{name}` is named like an operator, so it needs the type of an infix function, "
                        f"like `{name}:(Integer _ Integer -> Integer)`.")
        return
    if not is_lowercase(name):
        raise error(f"{kind} start with a lowercase letter: `{name}`.")


def wrap_section(exp: Expression, is_section: bool, position: Tuple[int, int], source: str) -> Expression:
    if not is_section:
        return exp
    return Lambda((Parameter(SECTION_PARAMETER),), exp, position=position, source=source)


@dataclass
class Step:
    """A step of a sequence. With a `name`, it's `name = expression`, and the steps after it can use `name`."""
    expression: Expression
    name: Optional[str] = None
    position: Optional[Tuple[int, int]] = None


def fold_steps(steps: List[Step]) -> Expression:
    last = steps[-1]
    if last.name is not None:
        raise ParseException(f"`{last.name} = ...` is the last step, so nothing uses `{last.name}`.",
                             position=last.position)
    result = last.expression
    for step in reversed(steps[:-1]):
        if step.name is not None:
            result = Let(step.name, step.expression, result, position=step.position,
                         source=f"{step.name} = {step.expression.source} ; {result.source}")
        else:
            result = Sequence(step.expression, result, position=step.expression.position,
                              source=f"{step.expression.source} ; {result.source}")
    return result


def parse_body(body: List[List[Token]], scope: Scope, lines: List[str]) -> Expression:
    """The lines of a body. Each line is a step, like after a `;`, unless it starts with a name that is missing its
    left argument (or with `|>`): then it continues the previous line, which is that argument."""
    section = [False]
    steps: List[Step] = []
    for tokens in body:
        while True:
            parser = ExpressionParser(tokens, lines)
            if steps and parser.continues(scope):
                last = steps.pop()
                parser = ExpressionParser(tokens, lines, last.expression)
                new_steps, scope = parser.steps(scope, None, last.expression)
                new_steps[0] = Step(new_steps[0].expression, last.name, last.position)
            else:
                new_steps, scope = parser.steps(scope, None if steps else section)
            steps += new_steps
            if not (parser.at(VerticalBar) and tokens[parser.pos].line != tokens[parser.pos - 1].line):
                parser.finish()
                break
            # A line that starts with `|` after a finished step (e.g., a whole guard) starts a new step.
            tokens = tokens[parser.pos:]
    result = fold_steps(steps)
    first = body[0][0]
    return wrap_section(result, section[0], (first.line, first.column), result.source)


@dataclass
class Header:
    """A definition before its body is parsed. The body can have several lines."""
    definition: Definition
    body: List[List[Token]]
    where: List[Header] = field(default_factory=list)


class Parser(TokenReader):
    def skip_line_ends(self) -> None:
        while self.at(LineEnd):
            self.pos += 1

    def header(self) -> Header:
        """`name:Type ! Effects param:Type ... = expression`, followed by indented sub-definitions."""
        name_token = self.peek()
        line = name_token.line if name_token else None
        name, result_type, type_shape = self.typed_name()
        effects = self.effects()
        params: List[Parameter] = []
        hole: Optional[int] = None
        while not self.at(Assignment):
            if self.at(Hole):
                if hole is not None:
                    raise self.error(f"Only one _ is allowed in the definition of `{name}`.")
                hole = len(params)
                self.next()
            else:
                token = self.peek()
                param_name, param_type, param_shape = self.typed_name()
                check_parameter_name(param_name, lambda message: self.error(message, token), param_shape)
                params.append(Parameter(param_name, param_type, param_shape,
                                        position=(token.line, token.column) if token else None))
        self.expect(Assignment, "=")
        first_line = self.line_tokens()
        body = [first_line] if first_line else []
        sub_headers: List[Header] = []
        if self.at(ScopeOpen):
            self.next()
            # The indented block has more lines of the body, then the sub-definitions. If the body starts on the line
            # of the `=`, its other lines continue that line. Otherwise, each line is a step (see `parse_body`).
            continues_first_line = bool(first_line)
            while not self.at(ScopeClose):
                if self.at(Name) and isinstance(self.peek(1), Colon):
                    sub_headers.append(self.header())
                elif sub_headers:
                    raise self.error("The lines of a body must come before the sub-definitions.")
                elif self.at(ScopeOpen):
                    raise self.error("A line of a body can't be indented further.")
                elif continues_first_line:
                    body[0] += self.line_tokens() + self.continuation()
                elif self.at(VerticalBar) and body:
                    # Maybe the next case of a guard on the lines before. If that one is finished, it's a new step
                    # (see `parse_body`).
                    body[-1] += self.line_tokens() + self.continuation()
                else:
                    body.append(self.line_tokens() + self.continuation())
            self.expect(ScopeClose, "the end of the indented block")
        if not body:
            raise ParseException(f"Expected the body of `{name}`.", line)
        if hole is not None and hole > 1:
            raise ParseException(f"Only one parameter can be on the left of the _ in `{name}`.", line)
        if hole is not None and not params:
            raise ParseException("A _ needs parameters.", line)
        if params:
            left = 1 if hole == 1 else 0
            shape = Shape(left, len(params) - left)
        else:
            # A constant of a function type, e.g., `sumOfSquares:(List[Integer] _ -> Integer) = map square sum`.
            shape = type_shape
        if is_operator(name) and shape != Shape(1, 1):
            raise ParseException(f"The operator `{name}` needs one parameter on each side, like `a:A _ b:B`.", line)
        definition = Definition(name, params, result_type, effects, None, shape, line=line)
        return Header(definition, body, sub_headers)

    def continuation(self) -> List[Token]:
        """The tokens of the lines that are indented further than a line of a body. They continue that line.
        After a line that ends with `->`, the lines of the indented block are steps, like the lines of a body: their
        ends become `LineStep`s (unless the next line starts with `|`, the next case of a guard)."""
        tokens: List[Token] = []
        if not self.at(ScopeOpen):
            return tokens
        blocks: List[Optional[Tuple[int, int]]] = []
        while True:
            token = self.next()
            if isinstance(token, ScopeOpen):
                before = next((t for t in reversed(self.tokens[:self.pos - 1]) if not isinstance(t, LineEnd)), None)
                blocks.append((before.line, before.column) if isinstance(before, Arrow) else None)
            elif isinstance(token, ScopeClose):
                blocks.pop()
                if not blocks:
                    return tokens
                if blocks[-1] is not None and not self.at(ScopeOpen, ScopeClose, VerticalBar, LineEnd):
                    # Back from lines indented further to the next line of a block.
                    tokens.append(LineStep(block=blocks[-1], line=token.line, column=token.column))
            elif not isinstance(token, LineEnd):
                tokens.append(token)
            elif blocks[-1] is not None and not self.at(ScopeOpen, ScopeClose, VerticalBar):
                tokens.append(LineStep(block=blocks[-1], line=token.line, column=token.column))

    def line_tokens(self) -> List[Token]:
        """The tokens up to the end of the line."""
        start = self.pos
        while not self.at(LineEnd):
            self.next()
        tokens = self.tokens[start:self.pos]
        self.next()
        return tokens

    def type_definition(self) -> TypeDefinition:
        """`Name[a, b] := Constructor field:Type ... | Constructor ...`"""
        name_token = self.expect(Name, "a type name")
        name = name_token.value
        if is_lowercase(name):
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
        # The constructors can also be on indented lines, each starting with `|`.
        in_block = self.at(LineEnd) and isinstance(self.peek(1), ScopeOpen)
        if in_block:
            self.next()
            self.next()
            if self.at(VerticalBar):
                self.next()
        constructors = [self.constructor()]
        while True:
            if self.at(VerticalBar):
                self.next()
                constructors.append(self.constructor())
            elif in_block:
                self.expect(LineEnd, "| or the end of the line")
                if self.at(ScopeClose):
                    self.next()
                    break
                if not self.at(VerticalBar):
                    raise self.error("Expected | at the start of the line.")
            elif self.at(LineEnd) and isinstance(self.peek(1), ScopeOpen):
                self.next()
                self.next()
                in_block = True
                if not self.at(VerticalBar):
                    raise self.error("Expected | at the start of the line.")
            else:
                self.expect(LineEnd, "| or the end of the line")
                break
        return TypeDefinition(name, params, constructors, name_token.line)

    def constructor(self) -> Constructor:
        token = self.expect(Name, "a constructor")
        if is_lowercase(token.value) or is_operator(token.value):
            raise self.error(f"Constructor names start with an uppercase letter: `{token.value}`.", token)
        fields: List[Tuple[str, Type]] = []
        while self.at(Name):
            field_name, field_type, _ = self.typed_name()
            fields.append((field_name, field_type))
        return Constructor(token.value, fields)

    def program(self) -> Tuple[List[Header], List[TypeDefinition]]:
        headers: List[Header] = []
        types: List[TypeDefinition] = []
        self.skip_line_ends()
        while self.peek() is not None:
            if self.at(ScopeOpen):
                raise self.error("Unexpected indentation.")
            if isinstance(self.peek(1), (ColonEqual, LeftBracket)):
                types.append(self.type_definition())
            else:
                headers.append(self.header())
            self.skip_line_ends()
        return headers, types


def starts_atom(token: Optional[Token], scope: Scope) -> bool:
    """Whether the token starts a value that can't take a left argument (a literal, a list, parentheses, or a name
    without a left parameter)."""
    if isinstance(token, Name):
        shape = scope.lookup(token.value)
        return not is_operator(token.value) and (shape is None or shape.left == 0)
    return isinstance(token, (IntegerConstant, StringConstant, BoolConstant, NoneConstant, LeftParenthesis,
                              LeftBracket))


def describe_token(token: Token) -> str:
    if isinstance(token, Name):
        return f"`{token.value}`"
    if isinstance(token, (IntegerConstant, BoolConstant)):
        return f"`{str(token.value).lower()}`"
    if isinstance(token, StringConstant):
        return f'"{token.value}"'
    names = {LineEnd: "the end of the line", ScopeOpen: "an indentation", ScopeClose: "the end of a block",
             LeftParenthesis: "`(`", RightParenthesis: "`)`", LeftBracket: "`[`", RightBracket: "`]`",
             Comma: "`,`", Colon: "`:`", Assignment: "`=`", ColonEqual: "`:=`", Arrow: "`->`", VerticalBar: "`|`",
             Hole: "`_`", NoneConstant: "`none`", Bang: "`!`", Backslash: "`\\`", Pipe: "`|>`", Else: "`else`",
             SequenceToken: "`;`", LineStep: "the end of the line", Is: "`is`"}
    return names.get(type(token), type(token).__name__)


def add_unique(definitions: Dict[str, Definition], definition: Definition) -> None:
    if definition.name in definitions:
        raise ParseException(f"`{definition.name}` is defined twice.", definition.line)
    definitions[definition.name] = definition


def parse_bodies(headers: List[Header], scope: Scope, lines: List[str]) -> Dict[str, Definition]:
    definitions: Dict[str, Definition] = {}
    for header in headers:
        add_unique(definitions, header.definition)
    for header in headers:
        definition = header.definition
        param_shapes = {param.name: param.shape for param in definition.params}
        inner = Scope(param_shapes, scope)
        definition.where = parse_bodies(header.where, Scope(shape_of(
            {h.definition.name: h.definition for h in header.where}), inner), lines)
        try:
            definition.body = parse_body(header.body, Scope(shape_of(definition.where), inner), lines)
        except ParseException as e:
            e.locate(definition.line, definition.name)
            raise
    return definitions


def parse(source: str, tokens: List[Token], scope: Scope) -> Tuple[Dict[str, Definition], TypeDefinitions]:
    """Parses a whole program into definitions and type definitions.
    `scope` has the shapes of the names that are defined elsewhere (built-ins, prelude)."""
    from .data_types import type_definitions
    lines = source.split("\n")
    headers, type_list = Parser(tokens, lines).program()
    types: TypeDefinitions = {}
    generated: Dict[str, Definition] = {}
    for type_definition in type_list:
        if type_definition.name in types:
            raise ParseException(f"The type `{type_definition.name}` is defined twice.", type_definition.line)
        types[type_definition.name] = type_definition
        for definition in type_definitions(type_definition).values():
            add_unique(generated, definition)
    for header in headers:
        if header.definition.name in generated:
            raise ParseException(f"`{header.definition.name}` is defined twice.", header.definition.line)
    own = shape_of(generated) | {h.definition.name: h.definition.shape for h in headers}
    definitions = parse_bodies(headers, Scope(own, scope), lines)
    return generated | definitions, types


def parse_expression(source: str, scope: Scope) -> Expression:
    from .lexing import lex
    tokens = [t for t in lex(source) if not isinstance(t, LineEnd)]
    parser = ExpressionParser(tokens, source.split("\n"))
    expression = parser.full_expression(scope)
    parser.finish()
    return expression
