# todo

Things that fit the language as it is now.

- xor
- nested patterns, like `| e is Lst [Sym "define", Sym name, value] -> ...`?
- describe grammar is not context free https://en.wikipedia.org/wiki/Off-side_rule
- type aliases?
- traits/interfaces? (Not yet: `==`, `<` and `show` work for every type, which covered what the example programs
  needed. Behavior that differs per type is passed in as a function, or a struct of functions.)
- tailrec annotation that fails compilation of the function is not tail recursive?
- enums / sum type classes should have a fromString function, like a factory stuff
- explain no member functions, just structs and free functions
- support modules for encapsulation (done: `import name`; private helpers are sub-definitions. Maybe an explicit export list?)
- syntax highlighting bauen
- online playground bauen
- integer literals mit separator schreiben können: 1_234_562
- applications to implement for testing the language
    - hackerrank stuff (a few in examples/hackerrank)
    - tic tac toe (terminal+keyboard done, see examples/tic_tac_toe.bhg; ui+mouse open)
    - tetris
    - task-list ui
    - text editor
    - drawing application
    - database
    - calculator (done, see examples/calculator.bhg)
    - scheme interpreter (done, see examples/scheme)
    - webserver
    - ml library
    - chat client
    - spark-pandas-like thing
- Look into these
    - get inspiration from flix https://flix.dev/principles/
    - http://colinm.org/language_checklist.html
    - https://www.mcmillen.dev/language_checklist.html
    - https://gist.github.com/boppreh/3b88231b7af15af54d292963f3d79b02
- look into this: https://www.craftinginterpreters.com/contents.html

## Someday

Ideas for a much bigger language (performance, memory, more number types, compile targets).

- enforce elm architecture?
- math number types as types, natural, whole, real, rational, irrational
- mark functions as pure/state_depending/idempotent_state_changing/non_idempotent_state_changing etc., perhaps
  automatically -> thread safety becomes type safety
- support extensible records (structural typing for structs)?
- use nominal typing, but perhaps do allow structural typing for assignments with annotation?
- higher kinded types for functors, monads, etc. zum definieren vielleicht types: ":" generics: "::", higher-kinded
  types: ":::"?
- Compile time functions statt generics wie in
  zig? https://thume.ca/2019/07/14/a-tour-of-metaprogramming-models-for-generics/
- Plainly types verbieten? Also Alles named, keine pairs in prelude, etc.
- "bei compiler-errors den ganzen zweig vom AST als errorhaft markieren. Weitere Errors nur außerhalb davon anzeigen."
  geht das?
- using-statement wie in c#, zumindest wenns mit GC sein soll. geht das?
- kein ADL: https://en.m.wikipedia.org/wiki/Argument-dependent_name_lookup#Criticism
- Does it make sense to let function parameter names be part of the function type?
- typestates
  supporten? https://www.reddit.com/r/ProgrammingLanguages/comments/18x5g2v/what_do_you_guys_think_about_typestates/
- monadic function application als library function
- garbadge collection einstellbar (no gc, manual gc-call, ref-count, mark-and-sweep, Mark-Compact, Copying Collector),
  geht functional with deterministic destruction?
- execute stuff at end of scope like RAII or defer in Go? https://blog.golang.org/defer-panic-and-recover
- integer types mit fester bit-zahl, aber ein arch-abhängiger (fastest on machine)
- floats und double wie in IEEE-754, float32, float64
- easily create new types to avoid boolean
  blindness: https://github.com/quchen/articles/blob/master/algebraic-blindness.md https://softwareengineering.stackexchange.com/a/147983/104636
- compiler targets: php, c (llvm), JS (/webasm)
- units-of-measure like in F#: https://fsharpforfunandprofit.com/posts/units-of-measure/
- type safe / size save arrays/vectors/matrices. Append etc. wär mit freier function die ownership nimmt. append : vec<
  T, N> -> T -> vec<T, N+1>, braucht borroring rules wie in Rust, damit der übergebene vektor nicht kopiert werden muss,
  sondern der speicherbereich wiederverwendet werden kann. Andere dürften den input param der funktion danach dann nicht
  mehr nutzen.
- lib function um tuples and high-arity functions zu übergeben
- physic types (meter, sekunde usw.) wie in F# definierbar (opaque typedef), für calculation type safety. Wenn man dann
  dividiert oder so, ergibt das automatisch einen neuen type. Newton kann man dann auf kg*m/s^2 aliasen usw. x : Miles =
  100; y: Hour = 2; x/y => 50 Miles/Hour"
- type month = range 1 .. 12, und dann darf man nicht next_month = month + 1 sagen, sondern muss eine plus-funktion
  benutzen, die garantiert in der range bleibt.
- Parametersatz jeder function automatisch als struct type anbieten? Auch invocation damit erlauben
- compiler bauen
    - https://mlir.llvm.org/docs/Tutorials/Toy/
    - https://llvm.org/docs/tutorial/MyFirstLanguageFrontend/index.html
    - https://www.dabeaz.com/ply/ply.html
    - https://rainingcomputers.blog/dist/the_path_to_implementing_a_programming_language.md
    - https://en.wikipedia.org/wiki/Bootstrapping_(compilers)
