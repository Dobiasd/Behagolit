import sys

from .errors import BehagolitError
from .running import run_source


def main() -> None:
    if len(sys.argv) != 2:
        print("Usage: python3 -m compiler <file.bhg>", file=sys.stderr)
        sys.exit(2)
    path = sys.argv[1]
    with open(path, encoding="utf-8") as file:
        source = file.read()
    try:
        run_source(source)
    except BehagolitError as e:
        print(f"{path}: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    sys.setrecursionlimit(100000)
    main()
