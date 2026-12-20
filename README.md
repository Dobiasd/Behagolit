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

- [Ubiquefix notation](Ubiquefix.md)
- Functions are first-class values.
- Expressions are evaluated lazily.
- Everything is an expression. Definitions are immutable.
- The potential side effects of a function are reflected in its type.

## Example

```
main:None ! Output = 1 upTo 4 map square sum |> intToStr |> printLine

square:Integer x:Integer = x * x
```

`upTo`, `map` and `sum` come from the [prelude](compiler/prelude.bhg), where they are defined like this:

```
Node[a] := struct head:a tail:List[a]
List[a] := union None | Node[a]

map:List[b] xs:List[a] _ f:(a -> b) = xs List.match none mapNode
    mapNode:List[b] x:a rest:List[a] = Node (f x) (rest map f)

sum:Integer xs:List[Integer] _ = xs fold + 0
```

The `_` marks where the function name stands among its parameters, so `map` is used infix (`xs map f`) and `sum`
postfix (`xs sum`). `|>` passes a value to a prefix function. Operators (names made of symbols, like `+`,
`&&`, `++`, or your own `<>`) bind like in math (`1 + 2 * 3` is `7`); their first character sets the level. Named
functions bind tighter than operators. See [Ubiquefix notation](Ubiquefix.md) for
the rules.

Types start with an uppercase letter, type variables (generics) with a lowercase letter.

## Unions

A value of a union type can't be used where only one of its options is allowed: `Node.head` needs a `Node`, not a
`List`, which might be `none`. Every union `U` comes with `U.match`, which takes one branch per option, in the order
of the declaration. A branch is a function that gets the option's content (a struct's fields, or the value itself
for other types), or just a value for options without content, like `None`. Only the matching branch is evaluated.
So `xs List.match none mapNode` above is `none` for an empty list, and `mapNode` called with the head and the tail
otherwise.

`U.match` has the effects of its branches (see effect variables below).

## Effects

A definition that has side effects declares them with `!` after its type: `main:None ! Input, Output`. There are
two effects: `Input` (`readLine`, `readLines`) and `Output` (`printLine`). Function types carry their effects, too.
The type checker rejects undeclared effects, and a function with an effect can't be passed where a pure function is
expected.

An effect is counted where its expression is written, and it happens when its value is first needed. Because
evaluation is lazy, the order of effects is explicit: `a then b` evaluates `a`, then `b`.

```
main:None ! Input, Output = printLine "Your name?" then (readLine |> greet)
    greet:None ! Output name:String = "Hello, " ++ name |> printLine
```

Each written occurrence of an effectful expression runs at most once. So an argument is evaluated at most once:
`greet` can use `name` several times, and the line is read only once. But an effectful constant (e.g.
`line:String ! Input = readLine`) written twice runs twice: `line then line` reads two lines. Creating a section or a
partial application has no effect; calling it later does.

`readLines` is the lazy list of all remaining input lines:
`readLines map strToInt sum |> intToStr |> printLine` prints the sum of the numbers in the input.

### Effect variables

A lowercase name after `!` is an effect variable. It stands for the effects of a function passed in:

```
forEach:None ! e xs:List[a] _ f:(a -> None ! e) = xs List.match none forEachNode
    forEachNode:None ! e x:a rest:List[a] = f x then (rest forEach f)
```

So `xs forEach printLine` has the effect `Output`, and `xs forEach readAndPrint` has whatever `readAndPrint` has.
`map`, `filter` and `fold` stay pure on purpose: with lazy evaluation, their function is called only when (and if)
an element is needed, so effects in it would happen in a surprising order, or not at all. `forEach` runs them in
order.

## Usage

```
python3 -m compiler examples/sum_of_squares.bhg
python3 -m unittest compiler/test_interpretation.py
```

The interpreter is a Python prototype. It evaluates lazily (call-by-need).

## Etymology

- "Behag" comes from the German [behaglich](https://en.wiktionary.org/wiki/behaglich), meaning comfortable, cosy.
- "olit" is the second-person singular past indicative of the Finish [olla](https://en.wiktionary.org/wiki/olit), which
  means "to be".

So Behagolit could resemble something like "you were comfortable". (And maybe using Behagolit is the reason you now are in a different condition. ^_-)
