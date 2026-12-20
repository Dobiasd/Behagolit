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
main:None = result |> intToStr |> printLine
    result:Integer = numbers map square sum
        numbers:IntList = IntListElem 1 (IntListElem 2 (IntListElem 3 (IntListElem 4 none)))

IntListElem := struct head:Integer tail:IntList
IntList := union None | IntListElem

square:Integer x:Integer = x * x

map:IntList xs:IntList _ f:(Integer -> Integer) = ifElse (xs == none) none (IntListElem (f (IntListElem.head xs)) ((IntListElem.tail xs) map f))

sum:Integer xs:IntList _ = ifElse (xs == none) 0 ((IntListElem.head xs) + ((IntListElem.tail xs) sum))
```

The `_` marks where the function name stands among its parameters, so `map` is used infix (`xs map f`) and `sum`
postfix (`xs sum`). `|>` passes a value to a prefix function. See [Ubiquefix notation](Ubiquefix.md) for the rules.

## Usage

```
python3 -m compiler examples/sum_of_squares.bhg
python3 -m unittest compiler/test_interpretation.py
```

The interpreter is a Python prototype. It currently evaluates eagerly (except `ifElse`) and does not yet check side
effects.

## Etymology

- "Behag" comes from the German [behaglich](https://en.wiktionary.org/wiki/behaglich), meaning comfortable, cosy.
- "olit" is the second-person singular past indicative of the Finish [olla](https://en.wiktionary.org/wiki/olit), which
  means "to be".

So Behagolit could resemble something like "you were comfortable". (And maybe using Behagolit is the reason you now are in a different condition. ^_-)
