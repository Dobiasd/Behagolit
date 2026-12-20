import sys

from .running import run_source


def main() -> None:
    if len(sys.argv) != 2:
        print("Usage: python3 -m compiler <file.bhg>")
        sys.exit(1)
    with open(sys.argv[1], encoding="utf-8") as file:
        run_source(file.read())


if __name__ == "__main__":
    sys.setrecursionlimit(100000)
    main()
