"""The functions that come with a type definition like `List[a] := Empty | Node head:a tail:List[a]`:

- a constructor for each option: `Node 1 Empty` (`Empty` is a constant, because it has no fields),
- `List.match`, which tells the options apart: `xs List.match onEmpty onNode` is `onEmpty` for an empty list,
  and `onNode` called with the fields (`head` and `tail`) for a `Node`. Only the matching branch is evaluated.
- for types with only one constructor (structs), a postfix accessor for each field: `p Point.x`.
"""

from typing import Dict, List

from .errors import BehagolitError
from .syntax import Definition, Parameter, TypeDefinition, TypeVariable, Type, Shape, function_type
from .values import Data, Value, Thunk, apply


def fresh_name(preferred: List[str], taken: List[str]) -> str:
    return next(name for name in preferred + [f"r{i}" for i in range(100)] if name not in taken)


def type_definitions(td: TypeDefinition) -> Dict[str, Definition]:
    definitions: Dict[str, Definition] = {}
    for index, constructor in enumerate(td.constructors):
        params = [Parameter(name, t) for name, t in constructor.fields]

        def construct(*values: Value, name: str = constructor.name, index: int = index) -> Value:
            return Data(name, values, index)

        if params:
            definitions[constructor.name] = Definition(constructor.name, params, td.type, frozenset(), None,
                                                       Shape(0, len(params)), impl=construct)
        else:
            definitions[constructor.name] = Definition(constructor.name, [], td.type, frozenset(), None,
                                                       impl=construct)
    if len(td.constructors) == 1:
        for index, (field_name, field_type) in enumerate(td.constructors[0].fields):
            def access(value: Value, index: int = index) -> Value:
                assert isinstance(value, Data)
                return value.fields[index]

            name = f"{td.name}.{field_name}"
            definitions[name] = Definition(name, [Parameter("value", td.type)], field_type, frozenset(), None,
                                           Shape(1, 0), impl=access)
    definitions[f"{td.name}.match"] = match_definition(td)
    return definitions


def match_definition(td: TypeDefinition) -> Definition:
    """`value T.match branch1 branch2 ...`, one branch per constructor, in the order of the declaration."""
    result = TypeVariable(fresh_name(["r", "result"], td.params))
    effect = fresh_name(["e", "effects"], td.params + [result.name])
    branches: List[Parameter] = []
    for index, constructor in enumerate(td.constructors):
        fields = [t for _, t in constructor.fields]
        branch_type: Type = function_type(fields, result, frozenset({effect})) if fields else result
        branches.append(Parameter(f"on{constructor.name}", branch_type))
    names = [c.name for c in td.constructors]

    def match(value: Thunk, *branches: Thunk) -> Value:
        data = value()
        assert isinstance(data, Data)
        index = names.index(data.constructor)
        branch = branches[index]()
        return apply(branch, data.fields) if data.fields else branch

    name = f"{td.name}.match"
    if not names:
        raise BehagolitError(f"`{td.name}` needs at least one constructor.")
    # The branches that are functions are called by the match, so their effects are its effects.
    effects = frozenset({effect}) if any(c.fields for c in td.constructors) else frozenset()
    return Definition(name, [Parameter("value", td.type), *branches], result, effects, None,
                      Shape(1, len(branches)), impl=match, lazy=True)
