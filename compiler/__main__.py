import sys
from pathlib import Path

from .errors import BehagolitError
from .running import run_source

USAGE = """\
Usage:
  python3 -m compiler <file.bhg>       runs the program
  python3 -m compiler                  starts an interactive session
  python3 -m compiler -i <file.bhg>    starts an interactive session with the definitions of the file"""


def main() -> None:
    args = sys.argv[1:]
    if not args or args[0] == "-i":
        if len(args) > 2:
            print(USAGE, file=sys.stderr)
            sys.exit(2)
        from .repl import main as repl_main
        repl_main(args[1] if len(args) == 2 else None)
        return
    if len(args) != 1 or args[0].startswith("-"):
        print(USAGE, file=sys.stderr)
        sys.exit(2)
    path = args[0]
    with open(path, encoding="utf-8") as file:
        source = file.read()
    try:
        run_source(source, directory=Path(path).parent)
    except BehagolitError as e:
        sys.stdout.flush()  # The output so far comes before the error.
        # An error in an imported module names its file.
        print(str(e) if e.file is not None else f"{path}: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
