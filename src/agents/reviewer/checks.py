"""Named local checks. Never import, start or evaluate project code."""
import json
import warnings
from pathlib import PurePath

from src.domain.project import ToolError

TESTS = {".py": "python-compile", ".pyi": "python-compile",
         ".json": "json-parse", ".toml": "toml-parse"}
TEXT = {".txt", ".md", ".rst", ".c", ".cpp", ".h", ".hpp", ".js", ".ts"}


class CheckFailure(ToolError):
    """A parser diagnostic with a position in the candidate, if available."""
    def __init__(self, test, name, reason, line=None):
        self.test = test
        self.reason = reason
        self.line = line
        where = f", line {line}" if line else ""
        super().__init__(f"{test} failed in {name}{where}: {reason}")


def check(name, text):
    suffix = PurePath(name).suffix.lower()
    test = TESTS.get(suffix, "text-integrity")
    try:
        if "\x00" in text:
            raise ValueError("NUL in file")
        if test == "python-compile":
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                compile(text, "<task>", "exec", dont_inherit=True)
        elif test == "json-parse":
            json.loads(text, parse_constant=_reject_constant)
        elif test == "toml-parse":
            try:
                import tomllib
            except ImportError:
                raise ToolError("TOML checks require Python 3.11 or newer.") from None
            tomllib.loads(text)
        elif suffix not in TEXT:
            raise ToolError("No built-in check for that file type.")
        else:
            text.encode("utf-8")
    except SyntaxError as exc:
        raise CheckFailure(test, name, exc.msg, exc.lineno) from None
    except json.JSONDecodeError as exc:
        raise CheckFailure(test, name, exc.msg, exc.lineno) from None
    except ToolError:
        raise
    except (ValueError, RecursionError, OverflowError) as exc:
        raise CheckFailure(test, name, str(exc), getattr(exc, "lineno", None)) from None
    return test


def _reject_constant(value):
    raise ValueError(f"Invalid JSON constant {value}")
