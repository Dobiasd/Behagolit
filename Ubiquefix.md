# Idea: "ubiquefix" notation

This document describes the function-call syntax of Behagolit. Every example in it is covered by the tests in
`compiler/test_interpretation.py`.

## Common notations for function calls

### [Prefix notation](https://en.wikipedia.org/wiki/Polish_notation)

```
plus 1 2
```

Used by Haskell, Lisp, etc. Mainstream languages are similar regarding the order: `plus(1, 2)`.

### [Infix notation](https://en.wikipedia.org/wiki/Infix_notation)

```
1 + 2
```

Well known from mathematics, but usually only available for binary operators.

### [Postfix notation](https://en.wikipedia.org/wiki/Reverse_Polish_notation)

```
1 2 +
```

Used by stack-oriented languages like Forth or Factor, and by old calculators.

## The goal

Allow all three, so that code can be written in the order in which it is read. For example, given a list of integers,
a `map` function and a `sum` function, the sum of squares should be

```
numbers map square sum
```

i.e., a [pipeline](https://en.wikipedia.org/wiki/Pipeline_(Unix)) that reads from left to right, without a pipe
operator between the steps (like `|>` in F# or Elixir) or method-call syntax (like `numbers.map(square).sum()`).
(Behagolit has `|>` too, but only to feed values to functions that are declared prefix.)

## First attempt: let the types decide (does not work)

The first version of this idea was: every function can be used in any position, and fills its parameters with the
values next to it. If it's unclear which function is applied to which (e.g., `f g`), the type system decides,
because "there are no situations in which both ways would work".

That claim holds as long as there are no generics: for both `f g` and `g f` to be valid, the parameter type of `f`
would have to contain the type of `g`, which would have to contain the type of `f`, i.e., an infinite type.

But it breaks down as soon as generic functions exist. Consider

```
numbers map toString
```

with `map : List[a], (a -> b) -> List[b]` and a generic `toString : t -> String`. Both of the following type check:

- `map` takes `toString` as its function argument, giving a `List[String]`. (That's what was meant.)
- `toString` takes the partial application `numbers map` as its argument, giving a `String`. (Nonsense.)

The same happens with `id`, `const`, `print`, `Some`, function composition, etc. So in a language with generics,
"types decide" means that the parser must try multiple parses and pick the one that type checks, which

- makes parsing and type inference depend on each other (circularly),
- turns many mistakes (e.g., a forgotten argument) into a different, valid parse with a confusing error far away
  (or no error at all),
- forces a human reader to know all types to even see the structure of an expression.

## Second attempt: directional (bilateral) functions

The fix is to make the position of the parameters part of a function's *declaration*, like operator fixity in
Haskell or [mixfix operators](https://agda.readthedocs.io/en/latest/language/mixfix-operators.html) in Agda.
Types are then never used to choose between two parses.

### Declaring the shape of a function

A `_` among the parameters marks where the function name stands:

```
square:Integer x:Integer = x * x                       # prefix:  square 3
squared:Integer x:Integer _ = x * x                    # postfix: 3 squared
plus2:Integer a:Integer _ b:Integer = a + b            # infix:   40 plus2 2
minus2:Integer a:Integer b:Integer _ = a - b           # postfix with two parameters: 5 2 minus2
```

Without a `_`, a function is prefix. Names made of symbols (`+`, `==`, `&&`, `++`, or user-defined ones like `<>`)
are operators: always infix, with one parameter on each side. The built-in words (`plus`, `multiply`, `concat`, ...)
are prefix.

We call the number of parameters on the left and right side of the name the *shape* of the function.
The shape is part of the name, not of the type: `squared` and `square` both have the type `(Integer -> Integer)`, and
both can be passed where such a function is wanted.

A function-typed parameter gets its shape from its type annotation:

```
applyInfix:Integer f:(Integer _ Integer -> Integer) = 40 f 2
applyPrefix:Integer f:(Integer, Integer -> Integer) = f 40 2
```

### Resolution rules

An expression is a sequence of atoms (literals, names, and expressions in parentheses). It is read from left to
right, with a stack of finished values and at most one *waiting* function (one that still needs arguments from its
right).

1. If a function is waiting, the next atom becomes its next argument, as a whole, whatever its shape. So
   `numbers map squared` passes `squared` to `map`, even though `squared` is postfix.
2. Otherwise, the atom is processed:
    - A non-function value is pushed onto the stack.
    - A function takes its left arguments from the stack (the nearest value goes into the nearest parameter) and
      then waits for its right arguments.
    - If left arguments are missing, they become the parameters of the whole expression (a *section*).
      `% 3 == 0` is the function `x -> x % 3 == 0`.
3. When a function has all its arguments, its result is processed by rule 2 again. So if the result is a function
   itself, it continues to consume atoms (that's currying: `foo 40 2` works if `foo 40` returns a function).
   A returned function takes left arguments only if they are there; otherwise it's a value (no section). So
   `(flip prepend)` is just the flipped function, even though it is infix.
4. `x |> f a b` means `(f) x a b`. The pipe ends the expression on its left, which has to be a single value, and
   passes it as the first argument to the function on its right.
5. Operators bind like in math. When an operator (`+`, `*`, `==`, `&&`, ...) is processed by rule 2, its right
   operand is everything up to the next operator that does not bind tighter. An operator's first character sets
   its level (like in Scala), from loosest: `|`, `&`, `= ! < >`, `+ -`, `* / %`, all others (e.g. `^`).
   So a user-defined `<>` binds like `<`, and `++` like `+`. Named functions bind tighter than all operators,
   and `|>` looser.
   So `1 + 2 * 3` is `7`, `10 - 3 - 2` is `5`, and `2 * xs sum + 1` is `(2 * (xs sum)) + 1`.
   Only a bare operator in operator position counts: `xs fold + 0` passes `+` to `fold` (rule 1), and `(+)` is a
   plain prefix function.
6. At the end, a function still waiting becomes a partial application (`10 -` is `y -> 10 - y`), and exactly one value
   must remain. `1 2` or `plus 1 2 3` are errors.

Additionally, `(plus)`, i.e., a name in parentheses, is a prefix function, whatever its declared shape:
`(+) 1 2` is `3`. (Same as in Haskell.)

Apart from the operator levels, evaluation is strictly left to right. Operators of the same level are
left-associative: `10 - 3 - 2` is `5`. A section takes its parameter on the left of the whole expression:
`* 2 + 1` is `x -> x * 2 + 1`, and `+ 1 * 2` is `x -> x + 2`.

### Examples

```
1 + 2 * 3                                  # 7, operators bind like in math
(1 + 2) * 3                                # 9
numbers map square sum                     # sum (map numbers square)
numbers map squared sum                    # the same, with the postfix squared passed as an argument
numbers map square map square sum          # sum (map (map numbers square) square)
numbers filter (% 2 == 0) map (* 10) sum   # sections as arguments
numbers (map square sum)                   # a section is a reusable pipeline
numbers sum |> intToStr |> printLine       # |> feeds prefix functions
numbers |> map square |> sum               # |> also works with infix and postfix functions
numbers map (map square) sum               # type error: `map square` is (List[Integer] -> List[Integer]), not (Integer -> Integer)
1 upTo 15 mapToStr fizzBuzz joinedWith ", " |> printLine  # see examples/fizzbuzz.bhg
```

Sections and the pipe make it possible to write a whole definition as a pipeline:

```
sumOfSquares:(List[Integer] _ -> Integer) = map square sum
numbers sumOfSquares
```

A function at the start of an expression waits for its argument (rule 1). To use a function value as the left
argument of an infix function, pass it with `|>`:

```
fwdCompose:(Integer -> Integer) f:(Integer -> Integer) _ g:(Integer -> Integer) = composition
    composition:Integer x:Integer = g (f x)

inc fwdCompose twice                       # type error: `fwdCompose` is passed to `inc`
inc |> fwdCompose twice                    # fwdCompose inc twice
```

The `f g` question from the first attempt now has an answer that doesn't depend on types. With
`g:Integer h:(Integer -> Integer) = h 41` (prefix), `g f` passes `f` to `g`, and `f g` passes `g` to `f`, which is a
type error. Even if `g` was declared postfix (`h:(Integer -> Integer) _`), `f g` would pass `g` to `f`, because `f` is
waiting (rule 1). Passing `f` to the postfix `g` is written `f |> g`.

### Sequencing effects with `then`

`then` is an ordinary infix function (`a then b` evaluates `a`, then `b`), so rule 1 applies to it, too:
`printLine "a" then printLine "b"` means `(printLine "a" then printLine) "b"`. `then` returns the bare `printLine`
after printing "a", which then takes `"b"`. The order is still right, but writing `a then (printLine "b")` says
what is meant.

### Where types are still used

A bare name's shape comes from its declaration. Values that are not bare names (results of calls, expressions in
parentheses, partial applications) get their shape from their type. That's needed to know that, e.g., `foo 40`
returns a function, which then takes `2`. So the grammar is not context-free, but the parse is deterministic: there is
never more than one candidate, and type checking happens after each step, not as a way to choose.

With generics, the type of a call result can be a type variable that is not known yet. Such a value is treated as a
non-function. In practice, type variables are bound by the arguments before the result is needed: in `id square 3`,
`id` gets `square`, so its result is known to be `(Integer -> Integer)` and takes `3`.

The counterexample from the first attempt is no problem anymore: in `numbers map id`, `map` is infix, so `id` is its
argument. That `id` could also take `numbers map` as its argument (both would type check) doesn't matter, because
types never choose the parse.

### Prior art

- [Combinatory categorial grammar](https://en.wikipedia.org/wiki/Combinatory_categorial_grammar) (and the Lambek
  calculus) from linguistics has directional function types: `A\B` takes an `A` from the left, `B/A` takes an `A`
  from the right. That's very close to the shapes here. In natural language, such parses are ambiguous on purpose;
  here, declaring the shapes per name removes the ambiguity.
- [Agda](https://agda.readthedocs.io/en/latest/language/mixfix-operators.html) and Lean: mixfix operators like
  `if_then_else_`.
- Haskell: infix operators by fixity, sections like `(+ 1)`, and `(+)` to use an operator as a prefix function.
  Here, a section can be a whole chain, like `(% 3 == 0)`.
- F# and Elixir: the pipe operator `|>`. Like in Elixir, it fills the first parameter, so `x |> f a` is `f x a`.
- [Smalltalk](https://en.wikipedia.org/wiki/Smalltalk): unary messages are postfix (`3 squared printString`), and
  binary operators are evaluated left to right without precedence (`1 + 2 * 3` is `9`). Behagolit used to do
  that, too, but now follows math for its operators.
- [Prolog](https://www.swi-prolog.org/pldoc/man?predicate=op/3): `op/3` declares prefix, infix, or postfix operators
  per name, including words.
- An early sketch of this repository wrote directional types as `f: res <- A <- B <- C`. The `_` in
  `(A _ B -> C)` is the same idea, but it keeps the usual order of parameters.
- [Uniform function call syntax](https://en.wikipedia.org/wiki/Uniform_function_call_syntax) in D and Nim:
  `numbers.map(square).sum()`.
- Forth, Factor, Joy: postfix-only; the reader needs to know the arity of every word to see the structure.
  Behagolit needs the shape of every name, which is visible at its definition.

### Decisions

- Operators bind like in math (`1 + 2 * 3` is `7`). Their level comes from their first character, so a
  user-defined operator needs no precedence declaration. Named functions (also infix ones like `divisibleBy`)
  bind tighter than all operators: `(from + 1) upTo to` needs its parentheses, and `not a == b` is `(not a) == b`.
- Boolean operators are `&&` and `||` (not words), so they follow the operator rule, too.
- Effects are counted where an expression is written, and happen when its value is first needed. Each written
  occurrence of an effectful expression runs at most once (so arguments run once, and an effectful constant written
  twice runs twice). Effect variables (`! e`) pass the effects of a function argument on. `map`, `filter` and
  `fold` stay pure, because with lazy evaluation their function runs when (and if) an element is needed;
  `forEach` runs effects in order.
- Unions are strict: a `List` is not a `Node`. `U.match` takes one branch per option, in declaration order; a
  branch gets the option's fields, or is a plain value for options without content.
- A function returned by a call takes left arguments only if they're there, so sections only come from names
  written in the expression.
- Every definition needs a type annotation; there is no type inference.
- A function value as the left argument of an infix function needs `|>` (`inc |> fwdCompose twice`). Passing functions
  to the right (`map`, `filter`, `fold`) is much more common, and rule 1 keeps that free of parentheses.
- Sections don't need parentheses. That keeps one rule instead of two and allows point-free definitions like
  `sumOfSquares:(List[Integer] _ -> Integer) = map square sum`. A forgotten left argument still fails type checking,
  and the error says why the expression became a function.

### Is it good?

Still unknown. The pipeline style reads nicely, and the rules are small. (The first attempt was discussed
[on Reddit](https://www.reddit.com/r/ProgrammingLanguages/comments/1f2jofh/idea_ubiquefix_functioncall_syntax_prefix_infix/),
which led to this second attempt.)
