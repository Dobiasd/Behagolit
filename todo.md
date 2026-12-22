# todo

Things that fit the language as it is now.

- traits/interfaces, only once a program needs them: `==`, `<` and `show` work for every type, which covered what the
  example programs needed. Behavior that differs per type is passed in as a function, or a struct of functions.
- more programs to test the language with, like more HackerRank tasks
  (done: [calculator](examples/calculator.bhg), [tic tac toe](examples/tic_tac_toe.bhg),
  [Scheme interpreter](examples/scheme), [HackerRank](examples/hackerrank))
- a faster interpreter (a bytecode VM, see https://www.craftinginterpreters.com/contents.html), once the syntax is
  settled
- get inspiration from flix https://flix.dev/principles/

## Someday

Ideas for a much bigger language (performance, memory, more number types, compile targets).

- number types: integers with a fixed number of bits (and one that is the fastest on the machine), IEEE-754 floats
  (float32, float64), maybe natural, whole, rational and real numbers as types
- units of measure like in F# (https://fsharpforfunandprofit.com/posts/units-of-measure/): `x:Miles = 100`,
  `y:Hours = 2`, `x / y` is 50 Miles/Hours; Newton can be an alias of kg*m/s^2
- range types: `Month := range 1 .. 12`, where `month + 1` is not allowed, but a `plus` that stays in the range is
- sized vectors and matrices (`append : Vec[T, N] -> T -> Vec[T, N+1]`), with ownership like in Rust, so `append` can
  reuse the memory of its input
- configurable memory management (no GC, manual GC call, reference counting, mark-and-sweep, ...), and whether a
  functional language can have deterministic destruction
- typestates https://www.reddit.com/r/ProgrammingLanguages/comments/18x5g2v/what_do_you_guys_think_about_typestates/
- extensible records (structural typing for structs), or nominal typing with structural assignment by annotation
- higher-kinded types (for functors, monads, ...)
- after a compile error, mark the whole branch of the syntax tree as broken, and report further errors only outside of
  it
- compiler targets: C (LLVM), JS/WebAssembly
    - https://mlir.llvm.org/docs/Tutorials/Toy/
    - https://llvm.org/docs/tutorial/MyFirstLanguageFrontend/index.html
    - https://rainingcomputers.blog/dist/the_path_to_implementing_a_programming_language.md
    - https://en.wikipedia.org/wiki/Bootstrapping_(compilers)
