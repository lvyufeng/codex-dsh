"""Bounded feedback. Never interpolate stdout, arguments or raw assertion values."""

from pathlib import Path
import re


def shape(value):
    if type(value) in (str, bytes, list, dict):
        return f"{type(value).__name__}({len(value)})"
    return type(value).__name__


def example_hint(case, stdout):
    items = case.get("examples") or []
    hits = []
    for line in stdout.splitlines():
        match = re.fullmatch(
            r"FAILED test_dsh_examples\.py::test_example\[dsh(\d{1,2})\](?: - .*)?",
            line,
        )
        if not match or int(match[1]) >= len(items):
            continue
        i = int(match[1])
        path, func, _, expected = items[i]
        if not func.isidentifier() or path not in case["files"] + case["create"]:
            continue
        hint = f"Case #{i + 1} {path}::{func} expected {shape(expected)}"
        detail = re.search(
            r"DSH_DIFF_"
            + str(i)
            + r"=(bool|int|float|NoneType|(?:str|list|dict)\(\d{1,8}\)|other)/(lower|higher|different|type|whitespace|order)",
            stdout,
        )
        if detail:
            hint += f", actual {detail[1]} ({detail[2]})"
        else:
            exc = re.search(
                r"\b(IndexError|KeyError|ValueError|TypeError|AttributeError|ZeroDivisionError|OverflowError|ImportError|ModuleNotFoundError)\b",
                line,
            )
            if exc:
                hint += f", raised {exc[1]}"
        loc = re.search(
            r"(?m)^(?:/src/)?" + re.escape(path) + r":([1-9]\d{0,5}):", stdout
        )
        if loc:
            hint += f" at line {loc[1]}"
        hits.append(hint)
    return "; ".join(hits[:3])[:320]


def mismatch(index, expected, actual):
    kind = "whitespace" if expected.strip() == actual.strip() else "different"
    return f"Case #{index + 1} main expected {len(expected)} bytes, actual {len(actual)} bytes ({kind})"


def recovery_paths(case, root, output):
    """Only re-root an unambiguous module already in the immutable sandbox."""
    match = re.search(
        r"ModuleNotFoundError: No module named ['\"]([a-zA-Z_]\w*)", output
    )
    if not match:
        return []
    name = match[1]
    roots = set()
    for f in [
        *case.get("support", []),
        *case.get("context", []),
        *case.get("files", []),
        *case.get("create", []),
    ]:
        path = Path(f)
        if not (root / path).is_file():
            continue
        if path.name == name + ".py":
            parent = path.parent
        elif path.name == "__init__.py" and path.parent.name == name:
            parent = path.parent.parent
        else:
            continue
        if (
            not parent.is_absolute()
            and ".." not in parent.parts
            and ":" not in str(parent)
        ):
            roots.add(str(parent))
    return list(roots) if len(roots) == 1 else []
