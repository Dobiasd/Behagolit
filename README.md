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
main:None ! IO = 1 upTo 4 map square sum |> intToStr |> printLine

square:Integer x:Integer = x * x
```

`upTo`, `map` and `sum` come from the [prelude](compiler/prelude.bhg), where they are defined like this:

```
Node[a] := struct head:a tail:List[a]
List[a] := union None | Node[a]

map:List[b] xs:List[a] _ f:(a -> b) = ifElse (xs isEmpty) none (Node (f (Node.head xs)) ((Node.tail xs) map f))
sum:Integer xs:List[Integer] _ = xs fold + 0
```

The `_` marks where the function name stands among its parameters, so `map` is used infix (`xs map f`) and `sum`
postfix (`xs sum`). `|>` passes a value to a prefix function. See [Ubiquefix notation](Ubiquefix.md) for the rules.

Types start with an uppercase letter, type variables (generics) with a lowercase letter.

## Effects

A definition that has side effects declares them with `!` after its type: `main:None ! IO`. Function types carry their
effects, too: `forEach` from the prelude takes an `(a -> None ! IO)`. The type checker rejects undeclared effects,
and a function with an effect can't be passed where a pure function is expected (so `xs map printLine` is an error).

Because evaluation is lazy, the order of effects is explicit: `a then b` evaluates `a`, then `b`.

```
main:None ! IO = greet "Ada" then (1 upTo 3 map intToStr forEach printLine)
    greet:None ! IO name:String = concat "Hello, " name |> printLine
```

An effectful constant (e.g. `hello:None ! IO = printLine "Hello"`) is evaluated each time it is used, not once.
Creating a section or a partial application has no effect; calling it later does.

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
