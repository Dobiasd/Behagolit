# Idea: "ubiquefix" notation

This document describes the function-call syntax of Behagolit. The examples in it are covered by the tests in
[`tests/resolution.txt`](tests/resolution.txt) and [`tests/types.txt`](tests/types.txt).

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
(Behagolit has `|>` too, mainly to feed values to functions that are declared prefix.)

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

## Second attempt: directional functions

The fix is to make the position of the parameters part of a function's *declaration*, like operator fixity in
Haskell or [mixfix operators](https://agda.readthedocs.io/en/latest/language/mixfix-operators.html) in Agda.
The parser then knows the structure of every expression without looking at types.

### Declaring the shape of a function

A `_` among the parameters marks where the function name stands:

```
square:Integer x:Integer = x * x                       # prefix:  square 3
squared:Integer x:Integer _ = x * x                    # postfix: 3 squared
plus2:Integer a:Integer _ b:Integer = a + b            # infix:   40 plus2 2
```

At most one parameter can be on the left. (Earlier versions allowed more, like `5 2 minus2`, but no function used
that, and it made the rules much more complicated.) Without a `_`, a function is prefix.

Names made of symbols (`+`, `==`, `&&`, `++`, or your own, like `<>`) are *operators*: always infix, with one
parameter on each side. The built-in words (`plus`, `multiply`, `concat`, ...) are prefix.

The numbers of parameters on the left (0 or 1) and on the right are the *shape* of a name. The shape belongs to the
name, not to its type: `squared` and `square` both have the type `(Integer -> Integer)`, and both can be passed where
such a function is wanted. A parameter gets its shape from the `_` in its type annotation:

```
applyInfix:Integer f:(Integer _ Integer -> Integer) = 40 f 2
applyPrefix:Integer f:(Integer, Integer -> Integer) = f 40 2
```

A constant whose type is a function gets its shape from its type, too:
`sumOfSquares:(List[Integer] _ -> Integer) = map square sum` is used as `numbers sumOfSquares`.

A parameter can be named like an operator if its type is that of an infix function. Then it binds like an operator:

```
combine:Integer a:Integer _ <>:(Integer _ Integer -> Integer) b:Integer = a <> b * 2   # a <> (b * 2)
```

### Rules

An expression is read from left to right:

1. **A named function takes its arguments as single atoms**: literals, names, lambdas, or expressions in
   parentheses. A name is just a value there, whatever its shape, so `numbers map squared` passes `squared` to
   `map`, and `numbers fold + 0` passes `+`. If an expression ends before all arguments are there, the result is a
   partial application: `plus 1`, `numbers map`, `(10 -)`.
2. **After a value**, an infix or postfix name takes it as its left argument: `numbers map square sum` is
   `sum (map numbers square)`. Any other atom is an argument for the value, which must be a function then
   (functions are curried): `adder 40 2` is `(adder 40) 2`.
3. **Operators bind like in math**, and named functions bind tighter than all operators. An operator's right operand
   is everything up to the next operator that doesn't bind tighter. Its first character sets its level (like in
   Scala), from loosest: `|`, `&`, `= ! < >`, `+ -`, `* / %`, all others (like `^`). So `1 + 2 * 3` is `7`,
   `10 - 3 - 2` is `5`, `2 * numbers sum + 1` is `(2 * (numbers sum)) + 1`, and a user-defined `<>` binds like `<`.
4. **Sections**: an expression that starts with a name that is missing its left argument is a function of that
   argument: `% 2 == 0` is `\x -> x % 2 == 0`, and `map square sum` is `\xs -> xs map square sum`. A section in
   parentheses after a value takes that value: `numbers (map square sum)`. Elsewhere, a missing left argument is an
   error: `1 + * 2`.
5. **The pipe** `x |> f a b` is `f x a b`: `x` becomes the first argument of `f`, whatever `f`'s shape. It binds
   looser than all operators: `1 + 2 |> square` is `square (1 + 2)`. It's mainly for prefix functions:
   `numbers sum intToStr |> printLine`.
6. **`;`** separates the steps of a sequence (`printLine "a" ; printLine "b"`) and binds loosest of all.
7. **Lambdas** `\x y -> body` extend as far as possible: to the closing parenthesis, the next `|` (of a guard), or
   the end of the line, including any `;`. So `numbers map \x -> x * 2` works without parentheses, but
   `numbers map (\x -> x * 2) sum` needs them.
8. **Lines**: a body can start on the line after the `=` and go on over several indented lines (before the
   sub-definitions). Each line is a step, like after a `;`, unless it starts with a name that is missing its left
   argument, or with `|>`: then it continues the previous line, whose whole expression is that argument. (A line like
   `intToStr n`, with a postfix name written in front of its argument, is an error that says so.) A line ends
   a lambda. A line that starts with `|` is the next case of a guard (rule 10) on the lines before, if that guard is
   not finished yet. Otherwise, it starts a new step.
9. **Indentation**: a line indented under another one continues it, as if both were one line. A body that starts on
   the line of the `=` counts as indented less than the block under it, so the lines under it (before the
   sub-definitions) continue it, and are not steps. This is how a long expression, like a list, goes over several
   lines:

   ```
   winningLines:List[List[Integer]] = [
       [0, 1, 2], [3, 4, 5], [6, 7, 8],
       [0, 3, 6], [1, 4, 7], [2, 5, 8],
       [0, 4, 8], [2, 4, 6]]
   ```
10. **Guards** `| condition -> value | ... | else -> value` choose the value of the first case whose condition is
    true; only that value is evaluated. The `else` case is required, and ends the guard. A guard starts an expression
    (like a lambda, it's not an atom), and a `|` ends the value of a case, so guards can be nested without
    parentheses. The value of the `else` case extends as far as possible, like the body of a lambda. A condition ends
    at its `->`.

    ```
    classify:String n:Integer =
        | n < 0 -> "negative"
        | n == 0 -> "zero"
        | else -> "positive"
    ```
11. **Named steps**: a step `name = value` evaluates `value` once, and the steps after it can use it as `name`
    (without a type annotation; it's inferred). That's how a program uses an input, for example:

    ```
    play:None ! Input, Output board:List[String] _ player:String =
        board show
        printLine (player ++ ", your move:")
        cell = readLine
        | board isFree cell -> board replaceAt (cell strToInt - 1) player |> next
        | else -> printLine "That's not possible." ; board play player
    ```

    A named step can't be the last one (nothing would use it).
12. **Patterns**: a case of a guard can tell the options of a type apart: `| xs is Node x rest -> x + 1`. The case
    matches if `xs` was made with `Node`, and its value can use the fields by the names after the constructor (all of
    them, or none: `| v is Error -> true`). A field can also be `_` (anything), a literal (an equal value), or a
    pattern itself, in parentheses if it has fields: `| expr is Lst [Sym "define", Sym name, value]`, where `[a, b]`
    is a list of exactly these elements. The names of a pattern are all different.
    `T.match` is still there for handling every option (its type checks that none is missing); `is` is for when only
    some options matter, and the `else` case covers the others.
13. **Blocks**: a value after `->` (of a case, or of a lambda) that starts on the next line is a block. Its lines are
    steps, like the lines of a body (rule 8), and the end of a line ends a lambda or a guard on it.

    ```
    describe:String s:Shape _ =
        | s is Circle r ->
            size = | r > 2 -> "big" | else -> "small"
            "a " ++ size ++ " circle"
        | else -> "something else"
    ```

A whole body with steps:

```
main:None ! Input, Output =
    printLine "Squares:"
    numbers forEach \x -> x * x |> intToStr |> printLine
    printLine "Their sum:"
    numbers
    map square
    sum
    intToStr
    |> printLine
    name = readLine
    | name == "" -> printLine "Bye."
    | else -> printLine ("Bye, " ++ name ++ ".")
```

`(name)` is the function itself, whatever its shape: `(+) 1 2` is `3`, and `(plus2) |> f` passes `plus2` to `f`
(without the parentheses, `plus2 |> f` would be a section).

### Examples

```
1 + 2 * 3                                  # 7, operators bind like in math
numbers map square sum                     # sum (map numbers square)
numbers map squared sum                    # the same, with the postfix squared passed as an argument
numbers map square map square sum          # sum (map (map numbers square) square)
numbers filter (% 2 == 0) map (* 10) sum   # sections as arguments
numbers map \x -> x * 2                    # a lambda as the last argument
numbers (map square sum)                   # a section is a reusable pipeline
numbers sum intToStr |> printLine          # |> feeds prefix functions
numbers |> map square |> sum               # |> also works with infix and postfix functions
numbers map (map square) sum               # type error: `map square` is (List[Integer] -> List[Integer])
1 upTo 15 map fizzBuzz joinedWith ", " |> printLine  # see examples/fizzbuzz.bhg
```

A function at the start of an expression takes the next atom as its argument (rule 1). To use a function value as the
left argument of an infix function, pass it with `|>`:

```
fwdCompose:(Integer -> Integer) f:(Integer -> Integer) _ g:(Integer -> Integer) = \x -> g (f x)

inc fwdCompose twice                       # type error: `fwdCompose` is passed to `inc`
inc |> fwdCompose twice                    # fwdCompose inc twice
```

The `f g` question from the first attempt now has an answer that doesn't depend on types: if `f` is prefix, `f g`
passes `g` to `f`. If `g` is postfix, `f g` still passes `g` to `f`, because `f` takes the next atom (rule 1).
Passing `f` to the postfix `g` is written `f |> g`.

The counterexample from the first attempt is no problem anymore: in `numbers map id`, `map` is infix, so `id` is its
argument. That `id` could also take `numbers map` as its argument (both would type check) doesn't matter, because
types never choose the parse.

### Parsing before type checking

The shapes come from the declarations, so the parser reads the headers of all definitions first, and then their
bodies. It's a [Pratt parser](https://en.wikipedia.org/wiki/Operator-precedence_parser#Pratt_parsing): a prefix name
starts an expression, an infix or postfix name continues it. The type checker runs afterwards and only checks the
structure; it never changes it. Values that are not names (results of calls, lambdas, expressions in parentheses)
have no shape. They are applied by rule 2, so `adder 40 2` works because `adder 40` returns a function.

### Grammar

The grammar is not context free, for two reasons, and both are handled before parsing proper:

- **Layout** (rules 8, 9 and 13), like Python's or Haskell's
  [off-side rule](https://en.wikipedia.org/wiki/Off-side_rule): the lexer turns indentation into INDENT and DEDENT
  tokens, and the ends of lines into NEWLINE tokens, which separate steps where a block expects them.
- **Shapes** (rules 1 to 4): whether a name takes a left argument depends on its declaration. Since the parser reads
  all headers first, every name token already has its shape when expressions are parsed. Below, `prefix`, `postfix`
  and `infix` are names of that shape, `operator` is a name made of symbols, and `name` is any name.

With these tokens, the rest is an ordinary grammar (`{x}` is any number of `x`, `[x]` is an optional `x`):

```
program     = { import | definition | typedef } ;
import      = "import" module { "." module } ;
typedef     = Type [ "[" var { "," var } "]" ] ":=" constructor { "|" constructor } ;
constructor = Constructor { field ":" type } ;
definition  = name ":" type [ "!" effects ] params "=" body [ INDENT { definition } DEDENT ] ;
params      = { param } [ "_" { param } ] ;         (* at most one parameter before the "_" *)
param       = name ":" type ;
type        = Type [ "[" type { "," type } "]" ] | var
            | "(" [ type "_" [ types ] | types ] "->" type [ "!" effects ] ")" ;   (* "_" as in params *)
types       = type { "," type } ;
effects     = effect { "," effect } ;
body        = steps | NEWLINE INDENT steps { NEWLINE steps } DEDENT ;

steps       = step { ";" step } ;
step        = [ name "=" ] ( pipeline | guard ) ;
pipeline    = chain { "|>" atom { atom } } ;
chain       = [ section ] operand { operator operand } ;   (* operators by level, see rule 3 *)
section     = ( postfix | infix { atom } | operator operand ) ;      (* only at the start, rule 4 *)
operand     = ( prefix { atom } | atom { atom } ) { postfix | infix atom } ;
atom        = literal | name | "(" ( steps | operator ) ")" | list | lambda ;
list        = "[" [ steps { "," steps } [ "," ] ] "]" ;
lambda      = "\" ( name | param ) { name | param } "->" value ;
guard       = { "|" case "->" value } "|" "else" "->" value ;
case        = steps | steps "is" pattern ;
pattern     = Constructor { field_pattern } | list_pattern ;
field_pattern = name | "_" | literal | Constructor | "(" pattern ")" | list_pattern ;
list_pattern  = "[" [ field_pattern { "," field_pattern } [ "," ] ] "]" ;
value       = steps | NEWLINE INDENT steps { NEWLINE steps } DEDENT ;
literal     = integer | string | "true" | "false" | "none" ;
```

A lambda and the `else` value of a guard extend as far as possible (to a closing parenthesis, a `|` of an outer
guard, or the end of the line), which the grammar above leaves ambiguous; it's resolved like the "dangling else":
the inner one takes everything. A line in a body that starts with `postfix`, `infix` or `|>` continues the line
before it instead of being a new step (rule 8).

### Prior art

- [Combinatory categorial grammar](https://en.wikipedia.org/wiki/Combinatory_categorial_grammar) (and the Lambek
  calculus) from linguistics has directional function types: `A\B` takes an `A` from the left, `B/A` takes an `A`
  from the right. That's very close to the shapes here. In natural language, such parses are ambiguous on purpose;
  here, declaring the shapes per name removes the ambiguity.
- [Agda](https://agda.readthedocs.io/en/latest/language/mixfix-operators.html) and Lean: mixfix operators like
  `if_then_else_`.
- Haskell: infix operators by fixity, sections like `(+ 1)`, `(+)` to use an operator as a prefix function,
  and lambdas that extend as far as possible. Here, a section can be a whole chain, like `(% 3 == 0)`.
- F# and Elixir: the pipe operator `|>`. Like in Elixir, it fills the first parameter, so `x |> f a` is `f x a`.
- [Smalltalk](https://en.wikipedia.org/wiki/Smalltalk): unary messages are postfix (`3 squared printString`), and
  binary operators are evaluated left to right without precedence (`1 + 2 * 3` is `9`). Behagolit used to do
  that, too, but now follows math for its operators.
- [Prolog](https://www.swi-prolog.org/pldoc/man?predicate=op/3): `op/3` declares prefix, infix, or postfix operators
  per name, including words.
- [Uniform function call syntax](https://en.wikipedia.org/wiki/Uniform_function_call_syntax) in D and Nim:
  `numbers.map(square).sum()`.
- Forth, Factor, Joy: postfix-only; the reader needs to know the arity of every word to see the structure.
  Behagolit needs the shape of every name, which is visible at its definition.

### Decisions

- At most one parameter on the left. That makes the parser a standard Pratt parser, and no program needed more.
- The structure of an expression comes from the syntax alone. Types never decide it.
- Operators bind like in math. Their level comes from their first character, so a user-defined operator needs no
  precedence declaration. Named functions (also infix ones like `divisibleBy`) bind tighter than all operators:
  `(from + 1) upTo to` needs its parentheses, and `not a == b` is `(not a) == b`.
- Boolean operators are `&&` and `||` (not words), so they follow the operator rule, too.
- A function value as the left argument of an infix function needs `|>` (`inc |> fwdCompose twice`). Passing functions
  to the right (`map`, `filter`, `fold`) is much more common, and rule 1 keeps that free of parentheses.
- Sections don't need parentheses. That keeps one rule instead of two and allows point-free definitions like
  `sumOfSquares:(List[Integer] _ -> Integer) = map square sum`. A forgotten left argument still fails type checking,
  and the error says why the expression became a function.
- Lambdas extend as far as possible, like in Haskell, so the common case (a lambda as the last argument, e.g., a
  branch of `.match`) needs no parentheses. Several steps go on several lines instead of after a `;`, which also
  ends the lambda.
- A line that starts with a name that is missing its left argument continues the previous line, the same way as a
  section takes the value on its left. So a long pipeline can have one step per line, without a pipe operator.
  A step whose value is not used must have effects; otherwise, it's an error, so a line that was meant to continue
  the previous one, but doesn't, is not silently ignored. The exception is a step of type `None`: it's allowed
  without effects, because it can still fail, like the assertion `| bad -> fail "..." | else -> none`. A line meant
  to continue the one before is very unlikely to be of type `None`.
- Guards are syntax, not a function: their cases are evaluated only when needed, the errors name the guard and its
  cases, and a `|` (which is reserved) ends a case, so they nest. `ifElse` stays, for short cases on one line.
- Named steps (`name = value`) are the way to evaluate something once and use it several times. A sub-definition
  without parameters that has effects runs again at each use instead, like a function without parameters.
- Parameters can be named like operators (if their type is infix), so a function passed in can bind like an operator.
  Names made of symbols are operators everywhere.

### Is it good?

Still unknown. The pipeline style reads nicely, and the rules are small. (The first attempt was discussed
[on Reddit](https://www.reddit.com/r/ProgrammingLanguages/comments/1f2jofh/idea_ubiquefix_functioncall_syntax_prefix_infix/),
which led to this second attempt.)

### Lessons from writing real programs

The [calculator](examples/calculator.bhg), [tic-tac-toe](examples/tic_tac_toe.bhg) and
[word count](examples/word_count.bhg) examples were written to find out how the language feels beyond small examples.

What worked well:

- Pipelines read like a description of the job, especially one step per line:
  `readLines`, `map (split " ")`, `fold append Empty`, `counted`, `sortBy ...`, `take 5`, `forEach ...`.
- Tagged unions and `T.match` with lambdas made the recursive-descent parser short. Sections like `(< 3)` and
  `(== s)` replaced many small lambdas.
- The effect checks never got in the way, and the type errors pointed at the right place.

What was missing, and was added:

- List literals (`[1, 2, 3]`). Without them, the winning lines of tic-tac-toe were a wall of `Node`.
- Long expressions over several lines (rule 9). Nested `ifElse` on one line was the main readability problem.
- Strings: `characters`, `split`. Lists: `takeWhile`, `dropWhile`, `any`, `all`, `contains`, `at`, `replaceAt`,
  `sortBy`. And `fail` for cases that can't happen.
- Accessors became postfix (`p Point.x`), so they read in the same direction as the rest:
  `left Parsed.value - right Parsed.value`.

What was still awkward then:

- You have to know the shape of each name to read or write a line. The typical mistakes were `c isWord` for a
  prefix `isWord`, and `show [1, 2] takeWhile (< 3)`, where a prefix `show` (a function of the program, not the
  built-in postfix one) takes only `[1, 2]`. The error messages
  catch both, but the cost is real. Making "subject-first" functions (like `show`, `isWord`) infix or postfix
  helps, and is a convention worth following.
- A named infix function binds tighter than anything, and takes its right arguments as atoms:
  `left Parsed.value op (right Parsed.value)` needs the parentheses.
- Several branches need nested `ifElse`. A multi-way conditional (guards) would read better.
- A sub-definition with effects runs again on each use, so `move:String ! Input = readLine` can't be used to name
  an input. The way out is a helper function: `readLine |> move`.

What changed after that (so only the first of these points, and the atoms after named infix functions, remain):

- Guards (rule 10) replaced the nested `ifElse`s.
- Named steps (rule 11) replaced helpers like `readLine |> move`: `cell = readLine`.
- An assertion like `| bad -> fail "..." | else -> none` can be a step: steps of type `None` don't need effects.
- `combine` in the calculator gets its operator as a parameter named `<>`, so `left Parsed.value <> right Parsed.value`
  needs no parentheses. For named infix functions, the rule stays: they take atoms on their right.
- The type errors for the two typical shape mistakes explain them: `"a" isWord` says that `isWord` takes no argument
  from its left, and `show [1, 2] takeWhile (< 3)` says that `show [1, 2]` is the left argument of `takeWhile`.
- The calculator shows `error` for a division by zero, instead of stopping.

### Second round: a Scheme interpreter and HackerRank tasks

The [tiny Scheme](examples/scheme/main.bhg) and the [HackerRank tasks](examples/hackerrank) found these:

- `T.match` needs a branch for every option. In the interpreter, most functions care about one option of a type with
  six (`| v is Num n -> n | else -> 0`), so the other five branches were noise. That's why patterns (rule 12) were
  added.
- A case of a guard often needs a step or two before its value. That's why blocks (rule 13) were added.
- The interpreter was split into [modules](README.md#modules) (values, reader, evaluator).
- Postfix names bind tighter than operators, which is easy to forget: `primary - secondary abs` is
  `primary - (secondary abs)`. The program printed `-15` instead of `15`, without an error. (This is the price of
  rule 3; it stays.)
- The conversions `strToInt` and `intToStr` were prefix, but were mostly used at the end of a pipeline:
  `readLine |> strToInt`. They are postfix now, like `show` and `characters` (a function of one main value is
  postfix): `readLine strToInt`. The price is parentheses around an argument with an operator: `(x * x) intToStr`.
- Patterns were flat: `| expr is Lst [Sym "define", Sym name, value]` needed nested guards over several lines.
  That's why patterns can be nested now (rule 12).
- No program needed interfaces (type classes): `==`, `<` and `show` work for every type, and what differs per type
  was passed in as a function.

