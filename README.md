![logo](https://github.com/Dobiasd/Behagolit/raw/main/logo/behagolit_small.png)

[![CI](https://github.com/Dobiasd/Behagolit/workflows/ci/badge.svg)](https://github.com/Dobiasd/Behagolit/actions)
[![(License MIT 1.0)](https://img.shields.io/badge/license-MIT%201.0-blue.svg)][license]

[license]: LICENSE


Behagolit
=========
**a toy programming language experiment**

## Disclaimer

Everything here is experimental, intended for my learning and entertainment, and probably not very useful to you, the reader. :)  

## Philosophy

- [Ubiquefix notation](Ubiquefix.md): functions can be prefix, infix, or postfix, so code reads from left to right.
- Functions are first-class values, and curried.
- Everything is an expression. Definitions are immutable.
- The potential side effects of a function are reflected in its type.
- Evaluation is strict, so effects happen in the order they are written.
- No methods: types are just data, and all functions are free functions. `xs map f` reads like a method call, but
  `map` is found by its name alone, never through the type of `xs`, so it's always clear which function is meant.

## Example

```
main:None ! Output = 1 upTo 4 map square sum |> intToStr |> printLine

square:Integer x:Integer = x * x
```

`upTo`, `map` and `sum` come from the [prelude](compiler/prelude.bhg), where they are defined like this (`map` a bit
simpler here; the prelude's version needs no stack for long lists):

```
List[a] := Empty | Node head:a tail:List[a]

map:List[b] ! e xs:List[a] _ f:(a -> b ! e) =
    | xs is Node x rest -> Node (f x) (rest map f)
    | else -> Empty

sum:Integer xs:List[Integer] _ = xs fold + 0
```

The `_` marks where the function name stands among its parameters, so `map` is used infix (`xs map f`) and `sum`
postfix (`xs sum`). `| xs is Node x rest -> ...` is the case of a guard for a list that is not empty, with its first
element `x` and the `rest`. `|>` passes a value to a prefix function. Operators (names made of symbols, like `+`,
`&&`, `++`, or your own `<>`) bind like in math (`1 + 2 * 3` is `7`); their first character sets the level. Named
functions bind tighter than operators. `\x rest -> ...` is a lambda. See [Ubiquefix notation](Ubiquefix.md) for the
rules.

Types start with an uppercase letter, type variables (generics) with a lowercase letter. Every definition has a type
annotation.

A guard chooses between several cases. Only the chosen value is evaluated:

```
fizzBuzz:String n:Integer =
    | n % 15 == 0 -> "FizzBuzz"
    | n % 3 == 0 -> "Fizz"
    | n % 5 == 0 -> "Buzz"
    | else -> n intToStr
```

## Types

A type definition lists its constructors, each with its fields:

```
Shape := Circle radius:Integer | Rectangle width:Integer height:Integer
Point := Point x:Integer y:Integer
Maybe[a] := Nothing | Just value:a
```

The constructors can also go on indented lines, each starting with `|`. Constructors are prefix functions
(`Circle 2`), or constants if they have no fields (`Nothing`). A program can define names of the prelude again (its
own `sum`, for example), but not its types and their constructors (`List`, `Empty`, `Node`). Every type `T` gets
`T.match`, which takes one branch per constructor, in the order of the declaration. A branch is a function of the
constructor's fields, or just a value for a constructor without fields:

```
area:Integer shape:Shape _ = shape Shape.match (\r -> 3 * r * r) (\w h -> w * h)
```

Only the matching branch is evaluated. When only some constructors matter, a case of a guard can test for one with
`is`, and name its fields:

```
radius:Integer shape:Shape _ =
    | shape is Circle r -> r
    | else -> 0
```

Patterns can be nested, with a constructor and its fields in parentheses. A field can also be `_` (anything) or a
literal, and `[a, b]` matches a list of exactly two elements:

```
command:String words:List[String] _ =
    | words is ["add", x, y] -> x ++ " + " ++ y
    | words is Node "say" rest -> rest joinedWith " "
    | words is [_] -> "one word"
    | else -> "unknown"
```

A type with a single constructor (a struct) also gets an accessor for each field, which is postfix: `p Point.x`.

## Evaluation and effects

Evaluation is strict: the arguments of a function are evaluated from left to right before it's called. Only guards,
`ifElse`, `&&`, `||` and `T.match` evaluate just the parts they need (the built-ins when they get all their arguments
at once). A call that is the last thing a function does (a tail call, like in `count` below) needs no stack, so
recursion works as a loop, also over millions of steps:

```
count:Integer n:Integer _ done:Integer = | n == 0 -> done | else -> (n - 1) count (done + 1)
```

A definition that has side effects declares them with `!` after its type: `main:None ! Input, Output`. There are
two effects: `Input` (`readLine`, `readLines`) and `Output` (`printLine`). Function types carry their effects, too.
The type checker rejects undeclared effects, and a function with an effect can't be passed where a pure function is
expected. Creating a lambda, a section or a partial application has no effect; calling it later does.

`a ; b` evaluates `a`, then `b`. A body can also start on the line after the `=` and go on over indented lines
(before the sub-definitions), where each line is such a step, unless it starts with a name that is missing its left argument (or with `|>`); then it continues
the previous line:

```
main:None ! Input, Output =
    printLine "Your name?"
    readLine |> greet
    printLine "Numbers, please:"
    readLines
    map strToInt
    sum
    |> intToStr
    |> printLine
    greet:None ! Output name:String = "Hello, " ++ name |> printLine
```

A step `name = value` evaluates `value` once, and the steps after it can use `name`:

```
main:None ! Input, Output =
    printLine "Your name?"
    name = readLine
    | name == "" -> printLine "Hello, stranger!"
    | else -> printLine ("Hello, " ++ name ++ "!")
```

The value of a step (except the last one) is not used, so a step without effects would do nothing. That's an error
(unless the step is of type `None`, like the assertion `| bad -> fail "..." | else -> none`), so a line that was meant
to continue the previous one can't be silently ignored.

A long expression continues on the lines indented under it (see [rule 9](Ubiquefix.md)). A value after `->` (of a
case of a guard, or of a lambda) that starts on the next line is a block of steps, too:

```
describe:String shape:Shape _ =
    | shape is Circle r ->
        size = | r > 2 -> "big" | else -> "small"
        "a " ++ size ++ " circle"
    | else -> "something else"
```

A definition without parameters is evaluated when it's first used. A pure one keeps its value (once per call of the
function it's defined in, for sub-definitions); one with effects runs again at each use, so
`line:String ! Input = readLine` reads a new line each time (to read it once, use a step: `line = readLine`). `readLines` reads all remaining lines into a list:
`readLines map strToInt sum |> intToStr |> printLine` prints the sum of the numbers in the input.

### Effect variables

A lowercase name after `!` is an effect variable. It stands for the effects of a function passed in:

```
map:List[b] ! e xs:List[a] _ f:(a -> b ! e) =
    | xs is Node x rest -> Node (f x) (rest map f)
    | else -> Empty
```

So `xs map square` has no effects, and `xs map shout` has whatever `shout` has. `filter`, `fold` and `forEach`
work the same way.

## Lists and strings

Integers can group their digits with `_`: `1_000_000`. `[1, 2, 3]` is a list (`Node 1 (Node 2 (Node 3 Empty))`). The [prelude](compiler/prelude.bhg) has the usual list
functions (`map`, `filter`, `fold`, `take`, `drop`, `takeWhile`, `any`, `all`, `contains`, `at`, `sorted`, `sortBy`,
`maximum`, ...). `==` and `<` (and `!=`, `>`, `<=`, `>=`) work for values of any type, as long as both sides have the
same type: numbers and strings as usual, lists like words in a dictionary, and the values of other types by their
constructors (in the order of the type definition), then by their fields. So there are no interfaces (type classes)
for equality, ordering or showing a value. Behavior that differs per type is passed in as a function.
Strings are joined with `++` and taken apart with `characters` (`"ab" characters` is `["a", "b"]`) and `split`
(`"a b" split " "` is `["a", "b"]`). `show` turns any value into text, as it would be written in a program
(`[1, 2] show` is `"[1, 2]"`). `fail "message"` stops the program with an error, which shows where in the program it
happened.

## Modules

`import geometry` at the start of a line makes the top-level definitions and types of the file `geometry.bhg` (next to
the importing file) available; `import shapes.circle` is the file `shapes/circle.bhg`. A module has no `main`, and it
can import other modules, but their names are not passed on: a program sees only the definitions and types of the
modules it imports itself (it can still use values of other types that it gets from them). To keep a
helper private, make it a sub-definition. A name can't come from two places (two modules, or a module and the program),
and a type name is defined only once among a program and all the modules it imports, also indirectly (otherwise values
of two types could meet that can't be told apart). Modules can't import each other in a cycle. Errors in a module name its file. See the [Scheme
interpreter](examples/scheme), which is split into modules.

## Examples

The [examples](examples) include a [calculator](examples/calculator.bhg) (a recursive-descent parser),
[tic-tac-toe](examples/tic_tac_toe.bhg), a [word count](examples/word_count.bhg), a [tiny Scheme](examples/scheme/main.bhg)
and a few [HackerRank tasks](examples/hackerrank). Each has the input and the
output of a run next to it.

## Usage

```
python3 -m compiler examples/sum_of_squares.bhg
python3 -m compiler examples/tic_tac_toe.bhg
python3 -m unittest compiler/test_behagolit.py
```

Without a file, `python3 -m compiler` starts an interactive session (`-i file.bhg` starts it with the definitions of
a file). It shows the value and the type of each expression, and `:p` shows how an expression is parsed:

```
> 1 upTo 4 map (* 2) sum
20 : Integer
> xs = [3, 1, 2]
xs = [3, 1, 2] : List[Integer]
> square:Integer x:Integer = x * x
defined `square`
> :p xs map square sum
(sum (map xs square))
> xs map square
[9, 1, 4] : List[Integer]
```

Type `:h` there for more.

The interpreter is a Python prototype: a lexer, a parser that knows the shapes of all names before it reads
expressions, a type checker, and a strict evaluator, which turns each expression into a Python closure the first time
it's evaluated, and runs tail calls in a loop. It's slow: about 2 seconds for a pipeline over 100,000 numbers. The tests are Behagolit programs and expressions with their
expected output, types, or errors, in [tests](tests).

## Etymology

- "Behag" comes from the German [behaglich](https://en.wiktionary.org/wiki/behaglich), meaning comfortable, cosy.
- "olit" is the second-person singular past indicative of the Finish [olla](https://en.wiktionary.org/wiki/olit), which
  means "to be".

So Behagolit could resemble something like "you were comfortable". (And maybe using Behagolit is the reason you now are in a different condition. ^_-)
