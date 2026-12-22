from typing import Optional, Tuple


class BehagolitError(Exception):
    """Base class of all errors in a Behagolit program (not in the interpreter itself)."""

    def __init__(self, message: str, line: Optional[int] = None, definition: Optional[str] = None,
                 column: Optional[int] = None, position: Optional[Tuple[int, int]] = None) -> None:
        """`position` is `(line, column)`, an alternative to giving both separately."""
        super().__init__(message)
        self.message = message
        self.line, self.column = position or (line, column)
        self.definition = definition
        # The file of an imported module, if the error is there (not in the program that was run).
        self.file: Optional[str] = None

    def locate(self, line: Optional[int], definition: Optional[str]) -> None:
        """Adds where the error happened, unless a more precise location (e.g., an inner definition) is known."""
        if self.line is None:
            self.line = line
        if self.definition is None:
            self.definition = definition

    def __str__(self) -> str:
        location = []
        if self.line:
            location.append(f"line {self.line}")
        if self.column:
            location.append(f"column {self.column}")
        if self.definition is not None:
            location.append(f"in `{self.definition}`")
        text = f"{', '.join(location)}: {self.message}" if location else self.message
        return f"{self.file}: {text}" if self.file is not None else text


class ParseException(BehagolitError):
    pass


class TypeCheckException(BehagolitError):
    pass

