"""Independent Python examples and explicitly separate patch-supplied tests."""

import json
from pathlib import Path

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

@pytest.mark.parametrize("path,func,args,expected", json.loads(%r))
def test_example(path, func, args, expected):
    spec = importlib.util.spec_from_file_location("_dsh_target", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    actual = getattr(module, func)(*args)
    assert json.dumps(actual, allow_nan=False, sort_keys=True) == json.dumps(expected, allow_nan=False, sort_keys=True)
"""
        % json.dumps(items, allow_nan=False)
    ).encode()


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
    if len(paths) > 6 or len({p.endswith(".py") for p in paths}) > 1:
        return []
    return sorted(paths)


def python_path(case, root):
    # Only use paths inside the isolated snapshot. Do not consult the live tree.
    paths = [root]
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
    if last.get("self_tests"):
        return "self"
    return "none"
