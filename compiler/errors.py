from typing import Optional


class BehagolitError(Exception):
    """Base class of all errors in a Behagolit program (not in the interpreter itself)."""

    def __init__(self, message: str, line: Optional[int] = None, definition: Optional[str] = None,
                 column: Optional[int] = None) -> None:
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column
        self.definition = definition

    def locate(self, line: Optional[int], definition: Optional[str]) -> None:
        """Adds where the error happened, unless a more precise location (an inner definition) is known already."""
        if self.line is None and self.definition is None:
            self.line = line
            self.definition = definition

    def __str__(self) -> str:
        location = []
        if self.line:
            location.append(f"line {self.line}")
        if self.column:
            location.append(f"column {self.column}")
        if self.definition is not None:
            location.append(f"in `{self.definition}`")
        return f"{', '.join(location)}: {self.message}" if location else self.message


class ParseException(BehagolitError):
    pass


class TypeCheckException(BehagolitError):
    pass


class UbiquefixException(TypeCheckException):
    pass
