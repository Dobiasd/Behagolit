import sys
import threading

from .errors import BehagolitError
from .running import run_source


def run_file(path: str) -> int:
    with open(path, encoding="utf-8") as file:
        source = file.read()
    try:
        run_source(source)
    except BehagolitError as e:
        print(f"{path}: {e}", file=sys.stderr)
        return 1
    except RecursionError:
        print(f"{path}: The recursion is too deep.", file=sys.stderr)
        return 1
    return 0


def main() -> None:
    if len(sys.argv) != 2:
        print("Usage: python3 -m compiler <file.bhg>", file=sys.stderr)
        sys.exit(2)
    # The interpreter is recursive, so deep recursion in a program needs a big Python stack.
    sys.setrecursionlimit(1_000_000)
    threading.stack_size(1024 * 1024 * 1024)
    exit_code = [1]
    thread = threading.Thread(target=lambda: exit_code.__setitem__(0, run_file(sys.argv[1])))
    thread.start()
    thread.join()
    sys.exit(exit_code[0])


if __name__ == "__main__":
    main()
