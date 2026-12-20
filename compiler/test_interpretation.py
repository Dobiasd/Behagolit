import contextlib
import io
import os
import unittest
import unittest.mock
from typing import Any, Optional

from .expressions import PrimitiveExpression, Variable, Constant, Juxtaposition, Parenthesized, Call, PartialCall
from .lexing import Name, Colon, Assignment, Semicolon, lex, Hole, ScopeOpen, ScopeClose
from .parsing import parse_type, parse_expression, parse
from .running import run_source, load
from .errors import BehagolitError, TypeCheckException, UbiquefixException, ParseException
from .type_signatures import TypeSignaturePrimitive, TypeSignatureFunction
from .ubiquefix import check_types, check_expression

INTEGER = TypeSignaturePrimitive("Integer")

INT_LIST = """
IntListElem := struct head:Integer tail:IntList
IntList := union None | IntListElem
oneTwoThree:IntList = IntListElem 1 (IntListElem 2 (IntListElem 3 none))
square:Integer x:Integer = x * x
squared:Integer x:Integer _ = x * x
map:IntList xs:IntList _ f:(Integer -> Integer) = xs IntList.match none mapElem
    mapElem:IntList x:Integer rest:IntList = IntListElem (f x) (rest map f)
sum:Integer xs:IntList _ = xs IntList.match 0 sumElem
    sumElem:Integer x:Integer rest:IntList = x + rest sum
"""


def value(x: Any) -> Any:
    """The result of a run, as plain Python data."""
    return x


def lit(x: Any) -> PrimitiveExpression:
    return PrimitiveExpression(x)


def resolved(source: str, expression: str) -> str:
    """Shows how an expression is resolved, e.g. `[plus 1 2]` for a call."""
    from .ubiquefix import describe
    resolved_definitions, prelude_definitions, types = load(source)
    exp = parse_expression(lex(expression))
    return describe(check_expression(exp, resolved_definitions, types, prelude_definitions).exp)


class TestBehagolit(unittest.TestCase):

    def test_lex(self) -> None:
        tokens = lex("main:None = printLine message")
        self.assertEqual([
            Name(value='main'),
            Colon(),
            Name(value='None'),
            Assignment(),
            Name(value='printLine'),
            Name(value='message'),
            Semicolon(),
        ], tokens)

    def test_lex_hole(self) -> None:
        self.assertEqual([Name("a"), Hole(), Name("_b"), Semicolon()], lex("a _ _b"))

    def test_parse_plain_type(self) -> None:
        self.assertEqual((TypeSignaturePrimitive("None"), 1), parse_type(lex("None")))

    def test_parse_function_type(self) -> None:
        self.assertEqual((TypeSignatureFunction(params=[TypeSignaturePrimitive("Integer"),
                                                        TypeSignaturePrimitive("Boolean")],
                                                return_type=TypeSignaturePrimitive("String")), 7),
                         parse_type(lex("(Integer, Boolean -> String)")))

    def test_parse_higher_order_function_type(self) -> None:
        self.assertEqual((TypeSignatureFunction(params=[TypeSignaturePrimitive("String"),
                                                        TypeSignatureFunction(
                                                            params=[
                                                                TypeSignaturePrimitive("String")],
                                                            return_type=TypeSignaturePrimitive("Boolean"))],
                                                return_type=TypeSignaturePrimitive("Integer")), 11),
                         parse_type(lex("(String, (String -> Boolean) -> Integer)")))

    def test_parse_directional_function_type(self) -> None:
        sig, _ = parse_type(lex("(Integer _ Integer -> Integer)"))
        assert isinstance(sig, TypeSignatureFunction)
        self.assertEqual(TypeSignatureFunction([INTEGER, INTEGER], INTEGER), sig)
        self.assertEqual(1, sig.left_arity)
        postfix, _ = parse_type(lex("(Integer _ -> Integer)"))
        assert isinstance(postfix, TypeSignatureFunction)
        self.assertEqual(1, postfix.left_arity)

    def test_parse_plain_expression(self) -> None:
        self.assertEqual(
            Juxtaposition([Variable("plus"), lit(1), lit(2)]),
            parse_expression(lex("plus 1 2")))

    def test_parse_parenthesised_expression(self) -> None:
        self.assertEqual(
            (Juxtaposition([
                Variable("plus"),
                Parenthesized(Juxtaposition([Variable("minus"), lit(3), lit(2)])),
                Parenthesized(Juxtaposition([Variable("multiply"), lit(4), lit(5)]))])),
            parse_expression(lex("plus (minus 3 2) (multiply 4 5)")))

    def test_parse_definition(self) -> None:
        definitions, _ = parse(lex("a:Integer = 1"))
        self.assertEqual({'a': Constant(expression=PrimitiveExpression(value=1),
                                        type_sig=TypeSignaturePrimitive("Integer"),
                                        sub_definitions={})}, definitions)

    def test_parse_infix_definition(self) -> None:
        definitions, _ = parse(lex("plus2:Integer a:Integer _ b:Integer = a + b"))
        sig = definitions["plus2"].type_sig  # type: ignore[attr-defined]
        self.assertEqual(1, sig.left_arity)

    def test_evaluate_simple_expression(self) -> None:
        self.assertEqual(value(3), run_source("", "plus 1 2"))

    def test_evaluate_nested_expression(self) -> None:
        self.assertEqual(value("5"), run_source("", "intToStr (plus (plus 1 1) (plus 1 (plus 1 1)))"))

    def test_with_definitions(self) -> None:
        source = "a:Integer = 1\nb:Integer=c\nc:Integer=2\nidentity:Integer x:Integer=x"
        self.assertEqual(value(3), run_source(source, "plus a (identity b)"))

    def test_variable(self) -> None:
        self.assertEqual(value("14"), run_source("fourteen:Integer = plus 10 4", "intToStr fourteen"))

    def test_higher_order_functions(self) -> None:
        source = """
apply:Integer f:(Integer->Integer) v:Integer = f v
square:Integer x:Integer = multiply x x
"""
        self.assertEqual(value(9), run_source(source, "apply square 3"))

    def test_scope(self) -> None:
        source = "y:Integer = plusTwo 40\n    plusTwo:Integer x:Integer = plus x two\n        two:Integer = 2"
        self.assertEqual(value(42), run_source(source, "y"))

    def test_first_expression_with_parentheses(self) -> None:
        self.assertEqual(value(42), run_source("", "(plus) 40 2"))

    def test_expression_starting_with_parentheses_and_returning_function(self) -> None:
        source = """
foo:(Integer -> Integer) x:Integer = helper
    helper:Integer y:Integer = plus x y
        """
        self.assertEqual(value(42), run_source(source, "(foo 40) 2"))
        self.assertEqual(value(42), run_source(source, "foo 40 2"))

    def test_partial_application_transformation(self) -> None:
        self.assertEqual(value(42), run_source("a:Integer = (plus 40) 2", "a"))

    def test_struct(self) -> None:
        self.assertEqual(value(True), run_source("Foo := struct x:Integer y:Boolean", "Foo.y (Foo 42 true)"))

    def test_union(self) -> None:
        self.assertEqual(value(True), run_source("Foo := union Boolean | Integer\nf:Foo = 42", "equal f 42"))

    def test_more_complex_higher_order_functions(self) -> None:
        source = """
main:None ! Output = printLine message
message:String = concat "Hello, world!" (concat "\\n" answerSentence)
    answerSentence:String = tellFact "answer" theAnswer
        tellFact:String name:String value:String = concat "The " (concat name (concat " is: " value))
    theAnswer:String = ifElse true fourtyTwoRepr "No."
        fourtyTwoRepr:String = intToStr fourtyTwo
            fourtyTwo:Integer = plus fourteen (plus 15 thirteen)
                thirteen:Integer = divide (plus (modulo 29 19) (plus (fib 8) sixty)) 7
                    sixty:Integer = plus (multiply 10 (TwoDigitNumber.tens weirdSixty)) (TwoDigitNumber.ones weirdSixty)
                        weirdSixty:TwoDigitNumber = TwoDigitNumber 6 0
                fourteen:Integer = sum (map oneTwoThree square)
                    oneTwoThree:IntList = IntListElem 1 (IntListElem 2 (IntListElem 3 none))
fib:Integer n:Integer = ifElse (less n 2) n (plus (fib (minus n 1)) (fib (minus n 2)))
TwoDigitNumber := struct tens:Integer ones:Integer
IntListElem := struct head:Integer tail:IntList
IntList := union None | IntListElem
sum:Integer xs:IntList = foldr plus 0 xs
foldr:Integer f:(Integer, Integer -> Integer) acc:Integer xs:IntList = xs IntList.match acc foldElem
    foldElem:Integer x:Integer rest:IntList = f x (foldr f acc rest)
map:IntList xs:IntList f:(Integer -> Integer) = xs IntList.match none mapElem
    mapElem:IntList x:Integer rest:IntList = IntListElem (f x) (map rest f)
square:Integer x:Integer = multiply x x"""
        self.assertEqual(value("Hello, world!\nThe answer is: 42"), run_source(source, "message"))

    def test_type_error_wrong_definition_tfype(self) -> None:
        definitions, type_aliases = parse(lex("foo:Integer = \"hi\""))
        self.assertRaises(TypeCheckException, check_types, definitions, type_aliases)

    def test_type_error_wrong_literal_argument_type(self) -> None:
        definitions, type_aliases = parse(lex("foo:Integer = plus 1 true"))
        self.assertRaises(TypeCheckException, check_types, definitions, type_aliases)

    def test_type_error_wrong_definition_argument_type(self) -> None:
        source = "foo:Integer = add 1 bar\nbar:Boolean = true\nadd:Integer x:Integer y:Integer = plus x y"
        definitions, type_aliases = parse(lex(source))
        self.assertRaises(TypeCheckException, check_types, definitions, type_aliases)

    def test_type_error_wrong_number_or_arguments(self) -> None:
        definitions, type_aliases = parse(lex("foo:Integer = plus 1"))
        self.assertRaises(TypeCheckException, check_types, definitions, type_aliases)

    def test_type_error_compound_function(self) -> None:
        definitions, type_aliases = parse(lex("foo:Integer x:String = plus 1 x"))
        self.assertRaises(TypeCheckException, check_types, definitions, type_aliases)

    # Ubiquefix notation: functions declare which parameters they take from the left.

    def test_infix_operators(self) -> None:
        self.assertEqual(value(3), run_source("", "1 + 2"))
        self.assertEqual(value(True), run_source("", "1 < 2"))

    def test_operator_precedence(self) -> None:
        self.assertEqual(value(7), run_source("", "1 + 2 * 3"))
        self.assertEqual(value(9), run_source("", "(1 + 2) * 3"))
        self.assertEqual(value(14), run_source("", "2 * 3 + 4 * 2"))
        self.assertEqual(value(5), run_source("", "10 - 3 - 2"))
        self.assertEqual(value(2), run_source("", "20 / 5 / 2"))
        self.assertEqual(value(True), run_source("", "1 + 1 == 2 && 2 * 2 == 4 || false"))
        self.assertEqual(value(True), run_source("", "1 < 2 || 1 / 0 == 0"))
        self.assertEqual("[+ 1 [* 2 3]]", resolved("", "1 + 2 * 3"))
        self.assertEqual("[|| [&& [== [+ 1 1] 2] true] false]", resolved("", "1 + 1 == 2 && true || false"))

    def test_user_defined_operators(self) -> None:
        source = """
^:Integer base:Integer _ exponent:Integer = ifElse (exponent < 1) 1 (base * (base ^ (exponent - 1)))
<>:String a:String _ b:String = a ++ ", " ++ b
plus2:Integer a:Integer _ b:Integer = a + b
withDigit:Integer x:Integer = x <+> 1
    <+>:Integer a:Integer _ b:Integer = a * 10 + b
"""
        # The first character sets the level: `^` binds tighter than `*`, `<>` looser than `++`.
        self.assertEqual(value(18), run_source(source, "2 * 3 ^ 2"))
        self.assertEqual(value(65), run_source(source, "1 + 2 ^ 6"))
        self.assertEqual(value("a, bc"), run_source(source, '"a" <> "b" ++ "c"'))
        # Named infix functions bind tighter than all operators.
        self.assertEqual(value(20), run_source(source, "2 plus2 3 * 4"))
        # Operators can be passed bare to a waiting function, and start sections.
        self.assertEqual(value(64), run_source(source, "1 upTo 3 fold ^ 2"))
        self.assertEqual(value(9), run_source(source, "3 (^ 2)"))
        self.assertEqual(value(21), run_source(source, "withDigit 2"))
        self.assertEqual(value([True, True, False]), [run_source("", e) for e in ["1 != 2", "2 <= 2", "1 >= 2"]])
        self.assertRaises(ParseException, run_source, "+++:Integer a:Integer = a", "1")
        self.assertRaises(ParseException, run_source, "<<:Integer a:Integer b:Integer _ = a", "1")
        self.assertRaises(ParseException, run_source, "f:Integer ++:Integer = 1", "1")
        self.assertRaises(ParseException, run_source, "|>:Integer a:Integer _ b:Integer = a", "1")

    def test_named_functions_bind_tighter_than_operators(self) -> None:
        self.assertEqual(value(13), run_source("", "1 + 1 upTo 3 sum * 2"))
        self.assertEqual(value(12), run_source("", "2 * 1 upTo 3 sum"))
        # A waiting function still takes the next atom, even an operator.
        self.assertEqual(value(24), run_source("", "1 upTo 4 fold * 1 + 1 - 1"))
        # `(+)` is not an operator, just a prefix function.
        self.assertEqual(value(3), run_source("", "(+) 1 2"))

    def test_sections_with_precedence(self) -> None:
        self.assertEqual(value(7), run_source("", "3 (+ 2 * 2)"))
        self.assertEqual(value(8), run_source("", "3 (* 2 + 2)"))
        self.assertEqual(value(True), run_source("", "4 (% 2 == 0)"))
        self.assertEqual(value(7), run_source("", "(10 -) 3"))
        self.assertRaises(UbiquefixException, run_source, "", "1 + * 2")

    def test_user_defined_infix_and_postfix(self) -> None:
        source = "plus2:Integer a:Integer _ b:Integer = a + b\nsquared:Integer x:Integer _ = x * x"
        self.assertEqual(value(42), run_source(source, "40 plus2 2"))
        self.assertEqual(value(16), run_source(source, "2 squared squared"))
        self.assertEqual(value(25), run_source(source, "2 plus2 3 squared"))

    def test_two_left_parameters(self) -> None:
        source = "minus2:Integer a:Integer b:Integer _ = a - b"
        self.assertEqual(value(3), run_source(source, "5 2 minus2"))
        self.assertEqual("[minus2 5 2]", resolved(source, "5 2 minus2"))

    def test_pipeline(self) -> None:
        self.assertEqual(value(14), run_source(INT_LIST, "oneTwoThree map square sum"))
        self.assertEqual(value(98), run_source(INT_LIST, "oneTwoThree map square map square sum"))
        self.assertEqual("[sum [map [map oneTwoThree square] square]]",
                         resolved(INT_LIST, "oneTwoThree map square map square sum"))

    def test_function_argument_is_not_applied(self) -> None:
        # A waiting function takes the next atom as a whole, so `square` is passed, not called with `sum`.
        self.assertEqual("[sum [map oneTwoThree square]]", resolved(INT_LIST, "oneTwoThree map square sum"))

    def test_waiting_function_takes_operators_as_arguments(self) -> None:
        # A waiting function takes the next atom, whatever its shape. So operators can be passed bare.
        self.assertEqual(value(14), run_source(INT_LIST, "oneTwoThree map squared sum"))
        self.assertEqual("[sum [map oneTwoThree squared]]", resolved(INT_LIST, "oneTwoThree map squared sum"))
        self.assertEqual(value(14), run_source(INT_LIST, "oneTwoThree map (squared) sum"))
        source = "foldr:Integer f:(Integer, Integer -> Integer) acc:Integer xs:Integer = f xs acc"
        self.assertEqual(value(3), run_source(source, "foldr + 1 2"))
        self.assertEqual(value(3), run_source(source, "foldr (+) 1 2"))

    def test_infix_parameter_passed_on_bare(self) -> None:
        source = INT_LIST + """
fold:Integer xs:IntList _ f:(Integer _ Integer -> Integer) acc:Integer = xs IntList.match acc foldElem
    foldElem:Integer x:Integer rest:IntList = rest fold f (acc f x)
"""
        self.assertEqual(value(6), run_source(source, "oneTwoThree fold * 1"))
        self.assertEqual(value(-6), run_source(source, "oneTwoThree fold - 0"))

    def test_parenthesized_name_is_prefix(self) -> None:
        self.assertEqual(value(3), run_source("", "(+) 1 2"))
        self.assertEqual(value(9), run_source(INT_LIST, "(squared) 3"))

    def test_function_passed_to_the_left(self) -> None:
        source = """
inc:Integer x:Integer = x + 1
twice:Integer x:Integer = x * 2
fwdCompose:(Integer -> Integer) f:(Integer -> Integer) _ g:(Integer -> Integer) = composition
    composition:Integer x:Integer = g (f x)
applyTo3:Integer f:(Integer -> Integer) _ = f 3
"""
        # A prefix function at the start would wait for an argument, so `|>` passes it on.
        self.assertRaises(TypeCheckException, run_source, source, "inc fwdCompose twice 3")
        self.assertRaises(TypeCheckException, run_source, source, "((inc) fwdCompose twice) 3")
        self.assertEqual(value(8), run_source(source, "(inc |> fwdCompose twice) 3"))
        self.assertEqual(value(7), run_source(source, "(twice |> fwdCompose inc) 3"))
        self.assertEqual(value(4), run_source(source, "inc |> applyTo3"))

    def test_types_never_choose_the_direction(self) -> None:
        # The original idea of ubiquefix would let `f g` mean `g f` if only that type checks.
        # Now the shape decides: `g` is prefix, so it is an argument of `f` here, which is a type error.
        source = """
f:Integer x:Integer = x + 1
g:Integer h:(Integer -> Integer) = h 41
gPostfix:Integer h:(Integer -> Integer) _ = h 41
"""
        self.assertEqual(value(42), run_source(source, "g f"))
        self.assertRaises(TypeCheckException, run_source, source, "f g")
        self.assertRaises(TypeCheckException, run_source, source, "f gPostfix")
        self.assertEqual(value(42), run_source(source, "f |> gPostfix"))

    def test_function_typed_parameter_with_shape(self) -> None:
        source = """
applyInfix:Integer f:(Integer _ Integer -> Integer) = 40 f 2
applyPrefix:Integer f:(Integer, Integer -> Integer) = f 40 2
"""
        self.assertEqual(value(42), run_source(source, "applyInfix (+)"))
        self.assertEqual(value(42), run_source(source, "applyInfix plus"))
        self.assertEqual(value(42), run_source(source, "applyPrefix (+)"))

    def test_left_section(self) -> None:
        # The left parameter stays open, so `- 1` is a postfix function.
        source = "decrement:(Integer _ -> Integer) = - 1"
        self.assertEqual(value(41), run_source(source, "42 decrement"))
        self.assertEqual(value(41), run_source("", "42 (- 1)"))
        self.assertEqual("{#1 -> [- #1 1]}", resolved("", "- 1"))

    def test_section_with_a_chain(self) -> None:
        # Missing left arguments become parameters of the whole expression, not only of the first operator.
        self.assertEqual("{#1 -> [== [% #1 3] 0]}", resolved("", "% 3 == 0"))
        self.assertEqual(value(True), run_source("", "9 (% 3 == 0)"))
        self.assertEqual(value(15), run_source("", "7 (* 2 + 1)"))
        source = INT_LIST + """
filter:IntList xs:IntList _ p:(Integer -> Boolean) = xs IntList.match none filterElem
    filterElem:IntList x:Integer rest:IntList = ifElse (p x) (IntListElem x (rest filter p)) (rest filter p)
sumOfSquares:(IntList _ -> Integer) = map square sum
"""
        self.assertEqual(value(4), run_source(source, "oneTwoThree filter (% 2 == 0) map square sum"))
        self.assertEqual(value(14), run_source(source, "oneTwoThree sumOfSquares"))
        self.assertEqual(value(14), run_source(source, "oneTwoThree (map square sum)"))
        # Sections can use parameters of the enclosing function.
        source += "countMultiples:Integer xs:IntList _ d:Integer = xs filter (% d == 0) map (* 0 + 1) sum\n"
        self.assertEqual(value(1), run_source(source, "oneTwoThree countMultiples 2"))
        self.assertEqual(value(3), run_source(source, "oneTwoThree countMultiples 1"))
        self.assertEqual(value(2), run_source(source, "oneTwoThree filter (== 2) sum"))
        # Nested sections have their own parameters.
        self.assertEqual(value(12), run_source(source, "oneTwoThree (map (* 2 + 1) map (- 1) sum)"))

    def test_left_associative(self) -> None:
        self.assertEqual(value(5), run_source("", "10 - 3 - 2"))
        self.assertEqual(value(2), run_source("", "100 / 10 / 5"))

    def test_pipe(self) -> None:
        source = INT_LIST + "add:Integer a:Integer b:Integer = a + b\n"
        # `|>` passes everything on its left as the first argument of the function on its right.
        self.assertEqual(value("14"), run_source(source, "oneTwoThree map square sum |> intToStr"))
        self.assertEqual("[intToStr [sum [map oneTwoThree square]]]",
                         resolved(source, "oneTwoThree map square sum |> intToStr"))
        self.assertEqual(value(16), run_source(source, "oneTwoThree map square sum |> add 2"))
        self.assertEqual(value("16"), run_source(source, "oneTwoThree sum |> add 10 |> intToStr"))
        # Operators lose their fixity behind `|>`, like in parentheses.
        self.assertEqual(value(14), run_source(source, "oneTwoThree |> map square |> sum"))
        self.assertRaises(UbiquefixException, run_source, source, "|> intToStr")
        self.assertRaises(UbiquefixException, run_source, source, "1 |>")
        self.assertRaises(UbiquefixException, run_source, source, "1 |> 2")

    def test_right_section(self) -> None:
        source = "subtractFromTen:(Integer -> Integer) = 10 -"
        self.assertEqual(value(7), run_source(source, "subtractFromTen 3"))
        self.assertEqual(value(7), run_source("", "(10 -) 3"))

    def test_partial_application_in_pipeline(self) -> None:
        source = INT_LIST + "squareAll:(IntList _ -> IntList) = map square\n"
        self.assertEqual(value(14), run_source(source, "oneTwoThree squareAll sum"))
        self.assertEqual(value(14), run_source(INT_LIST, "oneTwoThree (map square) sum"))
        self.assertRaises(TypeCheckException, run_source, INT_LIST, "oneTwoThree map (map square) sum")

    def test_three_parameters_partial(self) -> None:
        source = "f:Integer a:Integer _ b:Integer c:Integer = (a * 100) + (b * 10) + c"
        self.assertEqual(value(123), run_source(source, "1 f 2 3"))
        self.assertEqual(value(123), run_source(source, "(1 f 2) 3"))
        self.assertEqual(value(123), run_source(source, "1 (f 2 3)"))
        self.assertEqual("[f 1 2 ?]", resolved(source, "1 f 2"))
        self.assertEqual("{#1 -> [f #1 2 3]}", resolved(source, "f 2 3"))

    def test_leftover_values_are_an_error(self) -> None:
        self.assertRaises(UbiquefixException, run_source, "", "1 2")
        self.assertRaises(UbiquefixException, run_source, "", "plus 1 2 3")

    def test_infix_definition_used_in_its_own_body(self) -> None:
        self.assertEqual(value(6), run_source(INT_LIST, "oneTwoThree sum"))

    def test_different_unions_are_not_compatible(self) -> None:
        source = """
IntListElem := struct head:Integer tail:IntList
IntList := union None | IntListElem
StrListElem := struct head:String tail:StrList
StrList := union None | StrListElem
ints:IntList = IntListElem 1 none
strLength:Integer xs:StrList = 0
"""
        self.assertRaises(TypeCheckException, run_source, source, "strLength ints")
        self.assertEqual(value(0), run_source(source, "strLength none"))

    def test_logical_operators(self) -> None:
        self.assertEqual(value(True), run_source("", "true && not false"))
        self.assertEqual(value(False), run_source("", "false || false"))
        self.assertEqual(value(True), run_source("", "1 < 2 && true"))
        self.assertRaises(TypeCheckException, run_source, "", "1 && true")

    def test_main(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(value(None), run_source('main:None ! Output = printLine "hi"'))
        self.assertEqual("hi\n", output.getvalue())

    def test_examples(self) -> None:
        examples_dir = os.path.join(os.path.dirname(__file__), "..", "examples")
        expected = {
            "sum_of_squares.bhg": "30\n",
            "fizzbuzz.bhg": "1, 2, Fizz, 4, Buzz, Fizz, 7, 8, Fizz, Buzz, 11, Fizz, 13, 14, FizzBuzz\n",
            "greeting.bhg": "Hello, Ada\nSquares:\n1\n4\n9\n",
            "sum_input.bhg": "0\n",
        }
        self.assertEqual(set(expected), {f for f in os.listdir(examples_dir) if f.endswith(".bhg")})
        for file_name, expected_output in expected.items():
            with open(os.path.join(examples_dir, file_name), encoding="utf-8") as file:
                source = file.read()
            output = io.StringIO()
            with contextlib.redirect_stdout(output), unittest.mock.patch("sys.stdin", io.StringIO("")):
                run_source(source)
            self.assertEqual(expected_output, output.getvalue(), file_name)

    def test_resolved_structure(self) -> None:
        self.assertIsInstance(check_expression(parse_expression(lex("1 +")), {}, {}).exp, PartialCall)
        self.assertIsInstance(check_expression(parse_expression(lex("1 + 2")), {}, {}).exp, Call)


    def test_layout(self) -> None:
        tokens = lex("a:Integer = b\n    b:Integer = 1\n\n    # comment\nc")
        # One semicolon per line. Blank lines and comments are ignored, so they do not close the indented block.
        self.assertEqual([Semicolon, ScopeOpen, Semicolon, ScopeClose, Semicolon],
                         [type(t) for t in tokens if isinstance(t, (Semicolon, ScopeOpen, ScopeClose))])
        source = """
main:None ! Output = x |> concat y |> printLine
    x:String = "a # b"

    # The blank line and the comment do not end the block.
    y:String = "c"
"""
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            run_source(source)
        self.assertEqual("a # bc\n", stdout.getvalue())
        self.assertEqual(value(1), run_source("a:Integer = b\n\n    b:Integer = 1", "a"))
        self.assertEqual(value(1), run_source("a:Integer = b\n    # comment\n    b:Integer = 1", "a"))

    def test_error_locations(self) -> None:
        def error(source: str) -> str:
            with self.assertRaises(BehagolitError) as context:
                run_source(source, "a")
            return str(context.exception)

        self.assertEqual("line 2, column 13, in `b`: Unknown name `foo`.", error("a:Integer = 1\nb:Integer = foo 2"))
        self.assertEqual("line 2, column 21, in `b`: `+` expects Integer as argument 2, but `true` is Boolean.",
                         error("a:Integer = b\n    b:Integer = 1 + true"))
        self.assertEqual("line 2: `a` is defined twice.", error("a:Integer = 1\na:Integer = 2"))
        self.assertEqual("line 1, column 19: Expected ), but found the end of the line.", error("a:Integer = (1 + 2"))
        self.assertEqual("line 2: Indentation must be a multiple of 4 spaces.", error("a:Integer = 1\n  b:Integer = 2"))

    def test_lexical_scoping(self) -> None:
        # `f` sees the global `y`, not the parameter `y` of its caller.
        source = """
y:Integer = 1
f:Integer x:Integer = x + y
g:Integer y:Integer = f 10
"""
        self.assertEqual(value(11), run_source(source, "g 5"))

    def test_lazy_evaluation(self) -> None:
        source = INT_LIST + """
ones:IntList = IntListElem 1 ones
take:IntList n:Integer xs:IntList = ifElse (n == 0) none (xs IntList.match none takeElem)
    takeElem:IntList x:Integer rest:IntList = IntListElem x (take (n - 1) rest)
"""
        self.assertEqual(value(3), run_source(source, "take 3 ones sum"))
        # Unused arguments are never evaluated.
        self.assertEqual(value(1), run_source("first:Integer a:Integer b:Integer = a", "first 1 (1 / 0)"))
        self.assertEqual(value(False), run_source("", "false && 1 / 0 == 0"))

    def test_value_depending_on_itself(self) -> None:
        self.assertRaises(BehagolitError, run_source, "x:Integer = x + 1", "x")

    def test_a_union_does_not_fit_its_options(self) -> None:
        # `IntListElem.tail` returns an `IntList`, which may be `none`, so `IntListElem.head` can't take it.
        with self.assertRaises(TypeCheckException) as context:
            run_source(INT_LIST, "IntListElem.head (IntListElem.tail (IntListElem 1 none))")
        self.assertEqual("line 1, column 18: `IntListElem.head` expects IntListElem as argument 1, "
                         "but `(IntListElem.tail (IntListElem 1 none))` is IntList.", str(context.exception))
        # An option fits its union, though.
        self.assertEqual(value(None), run_source(INT_LIST + "empty:IntList = none", "empty"))

    def test_union_match(self) -> None:
        source = """
Circle := struct radius:Integer
Rect := struct width:Integer height:Integer
Shape := union Circle | Rect | Integer | None
area:Integer s:Shape _ = s Shape.match circle rect (* 1) 0
    circle:Integer r:Integer = 3 * r * r
    rect:Integer w:Integer h:Integer = w * h
"""
        self.assertEqual(value(12), run_source(source, "Circle 2 area"))
        self.assertEqual(value(6), run_source(source, "Rect 2 3 area"))
        self.assertEqual(value(5), run_source(source, "5 area"))
        self.assertEqual(value(0), run_source(source, "none area"))
        # The branches have to fit the options, and the result types have to fit each other.
        self.assertRaises(TypeCheckException, run_source, source, "Circle 2 Shape.match (* 1) (* 1) (* 1) 0")
        self.assertRaises(TypeCheckException, run_source, source, "5 Shape.match 0 (const 0) (* 1) \"x\"")
        # Only the matching branch is evaluated.
        self.assertEqual(value(1), run_source("", "1 upTo 1 List.match (1 / 0) const"))

    def test_union_match_used_as_a_value_keeps_its_effect_variable(self) -> None:
        helper = "\n    printHead:None ! Output x:Integer rest:List[Integer] = intToStr x |> printLine"
        self.assertEqual("1\n", self.run_printing(
            "main:None ! Output = (List.match) (1 upTo 2) none printHead" + helper))
        self.assertRaises(TypeCheckException, run_source,
                          "main:None = (List.match) (1 upTo 2) none printHead" + helper)
        partial = "m:((Integer, List[Integer] -> None ! Output) -> None{effects}) = 1 upTo 2 List.match none\n" \
                  "main:None ! Output = m printHead" + helper
        self.assertRaises(TypeCheckException, run_source, partial.format(effects=""))
        self.assertEqual("1\n", self.run_printing(partial.format(effects=" ! Output")))

    def test_effect_polymorphism(self) -> None:
        source = "twice:None ! e f:(None -> None ! e) = f none then (f none)\n"
        # The effect of the function passed in becomes the effect of the call.
        self.assertEqual("x\nx\n", self.run_printing(
            source + 'main:None ! Output = twice say\n    say:None ! Output n:None = printLine "x"'))
        self.assertRaises(TypeCheckException, run_source,
                          source + 'main:None = twice say\n    say:None ! Output n:None = printLine "x"')
        # A pure function can be passed, too.
        self.assertEqual(value(None), run_source(source + "nothing:None n:None = n\npure:None = twice nothing", "pure"))
        self.assertEqual(value(None), run_source("pure:None = 1 upTo 3 forEach (const none)", "pure"))
        # Inside, `e` is just a name: printing directly is not covered by it.
        self.assertRaises(TypeCheckException, run_source,
                          'bad:None ! e f:(None -> None ! e) = f none then (printLine "x")')
        # An effect variable has to come from a parameter.
        self.assertRaises(TypeCheckException, run_source, "bad:None ! e = none")
        self.assertRaises(TypeCheckException, run_source, "bad:None ! e n:Integer = none")
        # Two parameters sharing `e`: the call has the effects of both.
        both = "both:None ! e f:(None -> None ! e) g:(None -> None ! e) = f none then (g none)\n" \
               "out:None ! Output n:None = printLine \"x\"\nin:None ! Input n:None = readLine |> ignore\n" \
               "ignore:None s:String = none\n"
        self.assertRaises(TypeCheckException, run_source, both + "main:None ! Output = both out in")
        self.assertEqual("x\n", self.run_with_input(both + "main:None ! Input, Output = both out in", "a\n"))

    def test_sections_keep_effect_variables_open(self) -> None:
        self.assertRaises(TypeCheckException, run_source, "bad:(List[String] _ -> None) = forEach printLine")
        source = 'printAll:(List[String] _ -> None ! Output) = forEach printLine\n' \
                 'main:None ! Output = 1 upTo 3 map intToStr printAll'
        self.assertEqual("1\n2\n3\n", self.run_printing(source))

    def test_for_each_has_the_effects_of_its_function(self) -> None:
        source = "main:None ! Input, Output = 1 upTo 2 forEach echo\n" \
                 "    echo:None ! Input, Output n:Integer = readLine |> printLine"
        self.assertEqual("a\nb\n", self.run_with_input(source, "a\nb\n"))
        self.assertRaises(TypeCheckException, run_source, source.replace("! Input, Output =", "! Output =", 1))

    def test_union_options_must_be_distinguishable_at_runtime(self) -> None:
        for source in ["Maybe[a] := union None | a",
                       "Box[a] := struct v:a\nB := union Box[Integer] | Box[String]",
                       "U := union (Integer -> Integer) | (String -> String)",
                       "U := union List[Integer] | None",
                       "A := union B | None\nB := union A | Integer"]:
            with self.subTest(source=source):
                self.assertRaises(TypeCheckException, run_source, source, "1")

    def test_union_match_has_the_effects_of_its_branches(self) -> None:
        source = """
main:None {effects}= 1 upTo 2 List.match none printHead
    printHead:None ! Output x:Integer rest:List[Integer] = intToStr x |> printLine
"""
        self.assertRaises(TypeCheckException, run_source, source.format(effects=""))
        self.assertEqual("1\n", self.run_printing(source.format(effects="! Output ")))

    def test_prelude(self) -> None:
        self.assertEqual(value(55), run_source("square:Integer x:Integer = x * x", "1 upTo 5 map square sum"))
        self.assertEqual(value("1, 2, 3"), run_source("", "1 upTo 3 map intToStr joinedWith \", \""))
        self.assertEqual(value(5), run_source("", "1 upTo 10 filter (% 2 == 0) length"))
        self.assertEqual(value(24), run_source("", "1 upTo 4 fold * 1"))
        self.assertEqual(value(4), run_source("", "1 upTo 4 reverse List.match 0 const"))
        self.assertEqual(value(6), run_source("", "1 upTo 5 take 2 append (1 upTo 2) sum"))

    def test_generic_functions(self) -> None:
        source = """
id:a x:a = x
pair:List[a] x:a y:a = Node x (Node y none)
square:Integer x:Integer = x * x
"""
        self.assertEqual(value(5), run_source(source, "id 5"))
        # `id square` returns `square`, which then takes `3` (currying works with generic results, too).
        self.assertEqual(value(9), run_source(source, "id square 3"))
        # `(+ 1)` is postfix, so `id` returns a postfix function. It finds nothing on its left, so it's a value.
        self.assertRaises(UbiquefixException, run_source, source, "id (+ 1) 8")
        self.assertEqual(value(9), run_source(source, "8 (id (+ 1))"))
        self.assertEqual(value(3), run_source(source, "pair 1 2 sum"))
        self.assertRaises(TypeCheckException, run_source, source, "pair 1 \"x\"")
        self.assertRaises(TypeCheckException, run_source, source, "1 upTo 3 map intToStr sum")

    def test_generics_never_choose_the_parse(self) -> None:
        # The counterexample of the first attempt: with a generic `id`, both readings would type check.
        # The shapes decide: `map` is infix, so `id` is its argument.
        source = "id:a x:a = x"
        self.assertEqual("[map [upTo 1 3] id]", resolved(source, "1 upTo 3 map id"))
        self.assertEqual(value(6), run_source(source, "1 upTo 3 map id sum"))

    def test_type_variables_are_rigid_inside_their_definition(self) -> None:
        self.assertRaises(TypeCheckException, run_source, "bad:a x:Integer = x", "bad 1")
        self.assertRaises(TypeCheckException, run_source, "bad:a x:a = x + 1", "bad 1")
        # A sub-definition can use the type variables of its enclosing definition.
        source = """
twice:List[a] x:a = Node x rest
    rest:List[a] = Node x none
"""
        self.assertEqual(value(2), run_source(source, "twice true length"))

    def test_generic_types(self) -> None:
        source = """
Pair[a, b] := struct first:a second:b
swap:Pair[b, a] p:Pair[a, b] = Pair (Pair.second p) (Pair.first p)
"""
        self.assertEqual(value({"first": "x", "second": 1}), run_source(source, "swap (Pair 1 \"x\")"))
        self.assertRaises(TypeCheckException, run_source, source + "bad:Pair[Integer] = 1", "1")
        self.assertRaises(TypeCheckException, run_source, "bad:Lisst[Integer] = none", "1")
        self.assertRaises(BehagolitError, run_source, "List[a] := union None | Integer", "1")

    def test_programs_can_shadow_the_prelude(self) -> None:
        # The program's `map` is used by the program; the prelude keeps using its own.
        source = "map:Integer xs:List[Integer] _ f:(Integer -> Integer) = 42"
        self.assertEqual(value(42), run_source(source, "1 upTo 3 map (+ 1)"))
        self.assertEqual(value(3), run_source(source, "1 upTo 3 length"))

    def test_returned_operator_takes_left_arguments_only_if_there(self) -> None:
        source = """
flipIt:(Integer _ Integer -> Integer) f:(Integer, Integer -> Integer) = g
    g:Integer y:Integer _ x:Integer = f x y
subtracting:(Integer _ -> Integer) n:Integer = - n
"""
        # `flipIt (-)` returns an infix function. With nothing on its left, it is a value (no section).
        self.assertEqual(value(7), run_source(source, "3 (flipIt (-)) 10"))
        # `subtracting 3` returns a postfix function, which takes the `5` on its left.
        self.assertEqual(value(2), run_source(source, "5 subtracting 3"))

    def run_printing(self, source: str, expression: Optional[str] = None) -> str:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            run_source(source, expression)
        return stdout.getvalue()

    def test_effects_must_be_declared(self) -> None:
        with self.assertRaises(TypeCheckException) as context:
            run_source('greet:None = printLine "hi"')
        self.assertEqual("line 1, in `greet`: `greet` has the effect Output, but does not declare it. "
                         "Write `! Output` after its type.", str(context.exception))
        # Using an effectful constant or calling an effectful function has the effect, too.
        self.assertRaises(TypeCheckException, run_source, 'greet:None ! Output = printLine "hi"\nmain:None = greet')
        self.assertRaises(TypeCheckException, run_source, 'shout:None ! Output s:String = printLine s\n'
                                                          'main:None = shout "hi"')
        self.assertRaises(ParseException, run_source, 'main:None ! Nonsense = none')

    def test_effectful_functions_do_not_fit_pure_function_types(self) -> None:
        self.assertRaises(TypeCheckException, run_source, 'main:None ! Output = 1 upTo 3 map intToStr map printLine')
        self.assertEqual("1\n2\n3\n",
                         self.run_printing('main:None ! Output = 1 upTo 3 map intToStr forEach printLine'))

    def test_sections_and_partial_applications_keep_effects_for_later(self) -> None:
        # Creating a section does not run its effects, so `printSuccessor` is a pure constant.
        # The effect is part of its type, and happens when it's called.
        source = """
printSuccessor:(Integer _ -> None ! Output) = + 1 |> intToStr |> printLine
main:None ! Output = 1 upTo 2 forEach printSuccessor
"""
        self.assertEqual("2\n3\n", self.run_printing(source))
        self.assertRaises(TypeCheckException, run_source, "bad:(Integer _ -> None) = + 1 |> intToStr |> printLine")
        self.assertRaises(TypeCheckException, run_source, "bad:(String -> None) = printLine")
        source = 'printLater:(String -> None ! Output) = printLine\nmain:None ! Output = "a" |> printLater'
        self.assertEqual("a\n", self.run_printing(source))

    def test_effects_survive_generics_structs_and_parentheses(self) -> None:
        for source in ['main:None = 1 upTo 3 map intToStr forEach printLine',
                       'id:a x:a = x\nmain:None = id printLine "x"',
                       'Box := struct f:(String -> None ! Output)\nmain:None = Box.f (Box printLine) "x"',
                       'getLogger:(String -> None ! Output) ! Output = printLine "init" then printLine\n'
                       'main:(String -> None ! Output) = (getLogger)']:
            with self.subTest(source=source):
                self.assertRaises(TypeCheckException, run_source, source)

    def test_then_without_parentheses(self) -> None:
        # `then` takes the bare `printLine` (rule 1) and returns it after printing "a". Then it takes "b".
        source = 'main:None ! Output = printLine "a" then printLine "b"'
        self.assertEqual('[[then [printLine "a"] printLine] "b"]',
                         resolved(source, 'printLine "a" then printLine "b"'))
        self.assertEqual("a\nb\n", self.run_printing(source))

    def run_with_input(self, source: str, stdin: str) -> str:
        with unittest.mock.patch("sys.stdin", io.StringIO(stdin)):
            return self.run_printing(source)

    def test_read_once_and_use_twice(self) -> None:
        # The prompt comes first (`then`). Passing the read line to a function reads it once.
        source = """
main:None ! Input, Output = printLine "Name?" then (readLine |> greetTwice)
greetTwice:None ! Output name:String = printLine (concat "Hi " name) then (printLine (concat "Bye " name))
"""
        self.assertEqual("Name?\nHi Ada\nBye Ada\n", self.run_with_input(source, "Ada\nBob\n"))

    def test_effectful_constants_read_on_each_use(self) -> None:
        source = """
main:None ! Input, Output = printLine line then (printLine line)
line:String ! Input = readLine
"""
        self.assertEqual("a\nb\n", self.run_with_input(source, "a\nb\n"))

    def test_read_lines(self) -> None:
        source = "main:None ! Input, Output = readLines map strToInt sum |> intToStr |> printLine"
        self.assertEqual("6\n", self.run_with_input(source, "1\n2\n3\n"))
        self.assertEqual("0\n", self.run_with_input(source, ""))

    def test_reading_errors(self) -> None:
        with self.assertRaises(BehagolitError) as context:
            self.run_with_input('main:None ! Input, Output = readLine |> printLine', "")
        self.assertEqual("`readLine`: There is no more input.", str(context.exception))
        with self.assertRaises(BehagolitError) as context:
            self.run_with_input('main:None ! Input, Output = readLine |> strToInt |> intToStr |> printLine', "x\n")
        self.assertEqual('`strToInt`: "x" is not an integer.', str(context.exception))

    def test_input_and_output_are_separate_effects(self) -> None:
        self.assertRaises(TypeCheckException, run_source, 'main:None ! Output = readLine |> printLine')
        self.assertRaises(TypeCheckException, run_source, 'main:None ! Input = readLine |> printLine')
        self.assertRaises(TypeCheckException, run_source, 'name:String = readLine')

    def test_then(self) -> None:
        source = """
main:None ! Output = greet then (printLine "Bye") then greet
    greet:None ! Output = printLine "Hello"
"""
        # An effectful constant is evaluated each time it is used.
        self.assertEqual("Hello\nBye\nHello\n", self.run_printing(source))

    def test_division_by_zero(self) -> None:
        self.assertRaises(BehagolitError, run_source, "", "1 / 0")
        self.assertRaises(BehagolitError, run_source, "", "1 % 0")

    def test_errors_show_the_source(self) -> None:
        with self.assertRaises(TypeCheckException) as context:
            run_source(INT_LIST, "concat (oneTwoThree map square sum) \"!\"")
        self.assertEqual("line 1, column 8: `concat` expects String as argument 1, but `(oneTwoThree map square sum)` is Integer.",
                         str(context.exception))
        with self.assertRaises(TypeCheckException) as context:
            run_source(INT_LIST, "oneTwoThree sum |> concat \"!\"")
        self.assertEqual("line 1, column 1: `concat` expects String as argument 1, but `oneTwoThree sum` is Integer.",
                         str(context.exception))

    def test_section_errors_explain_the_section(self) -> None:
        with self.assertRaises(TypeCheckException) as context:
            run_source("a:Integer = * 2 + 1")
        self.assertEqual("line 1, column 13, in `a`: `a` should be Integer, but `* 2 + 1` is (Integer _ -> Integer). "
                         "It is a function, because `*` is missing its left argument.", str(context.exception))

if __name__ == '__main__':
    unittest.main()
