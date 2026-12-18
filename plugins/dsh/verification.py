"""Independent Python examples and explicitly separate patch-supplied tests."""

import json
from pathlib import Path
import re

CONTRACT = "test_dsh_examples.py"


def validate_examples(case, contents):
    items = case.get("examples")
    if items is None:
        return
    selected = case["files"] + case["create"]
    if (
        case["mode"] != "edit"
        or case.get("select")
        or case.get("build_target")
        or case.get("test")
        and not case["test"].endswith(".py")
        or CONTRACT in contents
        or CONTRACT in selected
        or not isinstance(items, list)
        or not 1 <= len(items) <= 16
    ):
        raise ValueError(
            "Use 1-16 Python examples with an edit and no selector or build"
        )
    if len(json.dumps(items, allow_nan=False)) > 8192:
        raise ValueError("Example limit exceeded")
    first = items[0]
    if (
        isinstance(first, list)
        and first
        and isinstance(first[0], str)
        and first[0].endswith((".java", ".cpp", ".cc", ".cxx", ".c", ".sh"))
    ):
        if case.get("test") or len(items) > 4 or first[0] not in selected:
            raise ValueError("Use 1-4 stdin cases for one selected file without a test")
        for item in items:
            if (
                not isinstance(item, list)
                or len(item) != 4
                or item[:2] != [first[0], "main"]
                or not isinstance(item[2], list)
                or len(item[2]) != 1
                or not isinstance(item[2][0], str)
                or not isinstance(item[3], str)
            ):
                raise ValueError("Expected [file, main, [stdin], stdout]")
        return
    for item in items:
        if (
            not isinstance(item, list)
            or len(item) != 4
            or item[0] not in selected
            or not item[0].endswith(".py")
            or not isinstance(item[1], str)
            or not item[1].isidentifier()
            or item[1].startswith("_")
            or not isinstance(item[2], list)
        ):
            raise ValueError("Expected [selected.py, public_function, args, expected]")


def contract_source(items):
    # Never interpret example data as program text. Materialize only in the verifier.
    return (
        """import importlib.util
import json
import sys
import pytest

cases = json.loads(%r)
@pytest.mark.parametrize("index,case", list(enumerate(cases)), ids=[f"dsh{i}" for i in range(len(cases))])
def test_example(index,case):
    path,func,args,expected=case
    spec = importlib.util.spec_from_file_location("_dsh_target", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    actual = getattr(module, func)(*args)
    if json.dumps(actual, allow_nan=False, sort_keys=True) != json.dumps(expected, allow_nan=False, sort_keys=True):
        kind=type(actual).__name__ if type(actual) in (int,float,bool,type(None)) else "other"
        if type(actual) in (str,list,dict):
            kind=f"{type(actual).__name__}({len(actual)})"
        diff="different"
        if type(expected)!=type(actual): diff="type"
        elif type(actual) in (int,float): diff="lower" if actual<expected else "higher"
        elif isinstance(actual,str) and actual.strip()==expected.strip(): diff="whitespace"
        elif isinstance(actual,list) and sorted(map(repr,actual))==sorted(map(repr,expected)): diff="order"
        pytest.fail(f"DSH_DIFF_{index}={kind}/{diff}",pytrace=False)
"""
        % json.dumps(items, allow_nan=False)
    ).encode()


def failed_example_path(case, stdout, failed):
    """Route only unambiguous failures. Never forward pytest output to writers."""
    items = case.get("examples") or []
    lines = [s for s in stdout.splitlines() if s.startswith("FAILED ")]
    if not failed or len(lines) != failed or failed > len(items):
        return None
    indexes = set()
    for line in lines:
        match = re.fullmatch(
            rf"FAILED {re.escape(CONTRACT)}::test_example\[dsh([0-9]{{1,2}})\](?: - .*)?",
            line,
        )
        if not match or int(match[1]) >= len(items):
            return None
        indexes.add(int(match[1]))
    paths = {items[i][0] for i in indexes}
    if len(indexes) == failed and len(paths) == 1:
        path = paths.pop()
        if path.endswith(".py") and path in case["files"] + case["create"]:
            return path
    return None


def supplied_tests(changed):
    paths = []
    for name in changed:
        p = Path(name)
        if (
            p.suffix == ".py"
            and (p.stem.startswith("test_") or p.stem.endswith("_test"))
        ) or (
            p.suffix in (".js", ".mjs", ".cjs") and p.stem.endswith((".test", ".spec"))
        ):
            paths.append(name)
        elif (p.suffix == ".java" and p.stem.endswith("Test")) or (
            p.suffix in (".c", ".cpp", ".cc", ".cxx")
            and (p.stem.startswith("test_") or p.stem.endswith("_test"))
        ):
            paths.append(name)
    if (
        any(n.endswith((".java", ".cpp", ".cc", ".cxx", ".c")) for n in paths)
        and len(paths) > 1
    ):
        return []
    if len(paths) > 6 or len({p.endswith(".py") for p in paths}) > 1:
        return []
    return sorted(paths)


def python_path(case, root):
    # Only use paths inside the isolated snapshot. Do not consult the live tree.
    paths = [root] + [root + "/" + p for p in case.get("_import_roots", [])]
    if case.get("matched_tests") or case.get("examples") or case.get("_self"):
        paths.append(root + "/src")
        for name in case.get("files", []) + case.get("create", []):
            parent = str(Path(name).parent)
            if name.endswith(".py") and parent != "." and ":" not in parent:
                paths.append(root + "/" + parent)
    return ":".join(dict.fromkeys(paths))


def verification_kind(case, last):
    if case.get("examples"):
        return "examples-tests" if case.get("test") else "examples"
    if case.get("matched_tests"):
        return "companion"
    if case.get("build_target"):
        return "build"
    if case.get("test"):
        return "explicit"
    if last.get("regression"):
        return "regression"
    if last.get("self_tests"):
        return "self"
    return "none"
