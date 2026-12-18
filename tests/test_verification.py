"""Check behavior using offline workers and the production isolated verifier."""

import json

import pytest
import brief
import controller
from checks import syntax_errors
import run
from verification import failed_example_path


@pytest.mark.parametrize(
    "ids,failed,owner",
    [
        (["dsh0", "dsh1"], 2, "a.py"),
        (["dsh0", "dsh2"], 2, None),
        (["dsh0", "dsh0"], 2, None),
        (["dsh1"], 2, None),
        (["dsh3"], 1, None),
        (["unknown"], 1, None),
        ([], 0, None),
    ],
)
def test_example_owner_requires_complete_evidence(ids, failed, owner):
    case = dict(
        files=["a.py"], create=["b.py"], examples=[["a.py"], ["a.py"], ["b.py"]]
    )
    lines = "\n".join(
        f"FAILED test_dsh_examples.py::test_example[{i}] - AssertionError" for i in ids
    )
    assert failed_example_path(case, lines, failed) == owner
    assert (
        failed_example_path(case, lines + "\nFAILED test_other.py::test", failed + 1)
        is None
    )


def test_failed_examples_retry_owner_and_recheck_whole_candidate(tmp_path, monkeypatch):
    from assignments import validate_members

    monkeypatch.setattr(run, "LAB", tmp_path)
    members, files, create = validate_members(
        [
            dict(task="uppercase", create=["labels.py"]),
            dict(task="sum", create=["counts.py"]),
            dict(task="review", stage=2),
        ]
    )
    calls = []

    def worker(child, model, prompt, session):
        calls.append(child.name)
        assert "sensitive" not in prompt and "test_dsh_examples" not in prompt
        if child.name == "1":
            if session:
                assert "Failing example target: labels.py" in prompt
            body = "def label(s): return s" + (".upper()" if session else "")
            (child / "work/labels.py").write_text(body)
        elif child.name == "2":
            (child / "work/counts.py").write_text("def total(x): return sum(x)")
        else:
            assert "Failing example" not in prompt
        return dict(code=0, session=child.name, reason="completed", summary="PASS")

    monkeypatch.setattr(run, "worker", worker)
    case = dict(
        mode="edit",
        workspace=str(tmp_path),
        issue="compose report",
        files=files,
        create=create,
        members=members,
        blind_review=True,
        examples=[["labels.py", "label", [x], x.upper()] for x in ("sensitive", "a")]
        + [["counts.py", "total", [x], sum(x)] for x in ([], [2], [1, 2])],
    )
    run.run(case, run.MODELS[0])
    root = next(tmp_path.glob("run-*"))
    rows = json.loads((root / "attempts.json").read_text())
    assert [r["test"]["passed"] for r in rows] == [3, 5]
    assert calls[2:] == ["3", "1", "3"]
    assert brief.brief(root)["status"] == "review"


def execute(tmp_path, monkeypatch, edits, **options):
    monkeypatch.setattr(run, "LAB", tmp_path)
    calls = []

    def worker(root, model, prompt, session):
        assert "test_dsh_examples" not in prompt
        assert not (root / "work/test_dsh_examples.py").exists()
        calls.append(session)
        for path, body in edits[len(calls) - 1].items():
            (root / "work" / path).write_text(body)
        return dict(
            model=model,
            reason="completed",
            code=0,
            session="same",
            steps=1,
            missing=0,
            usage={},
        )

    monkeypatch.setattr(run, "worker", worker)
    req, _ = controller.prepare_request(
        "apply", workspace=str(tmp_path), mode="edit", **options
    )
    run.run(req["case"], run.MODELS[0])
    root = next(tmp_path.glob("run-*"))
    return calls, brief.brief(root), json.loads((root / "summary.json").read_text())


def test_frozen_examples_and_automatic_retry(tmp_path, monkeypatch):
    calls, result, report = execute(
        tmp_path,
        monkeypatch,
        [{"x.py": "def f(x): return x"}, {"x.py": "def f(x): return x * 2"}],
        create=["x.py"],
        examples=[["x.py", "f", [0], 0], ["x.py", "f", ["a'b"], "a'ba'b"]],
    )
    assert calls == [None, "same"]
    assert result["tests"] == "0->2/2" and result["examples"] == 2
    assert report["verification_kind"] == "examples"
    assert not (tmp_path / "x.py").exists()


def test_combines_examples_with_nested_companion(tmp_path, monkeypatch):
    (tmp_path / "src/lib").mkdir(parents=True)
    (tmp_path / "src/lib/mathx.py").write_text("def f(x): return 0")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_mathx.py").write_text(
        "from mathx import f\ndef test_f(): assert f(4)==8"
    )
    _, result, report = execute(
        tmp_path,
        monkeypatch,
        [{"src/lib/mathx.py": "def f(x): return x*2"}],
        files=["src/lib/mathx.py"],
        examples=[["src/lib/mathx.py", "f", [2], 4]],
    )
    assert (
        result["tests"] == "0->2/2" and report["verification_kind"] == "examples-tests"
    )


def test_self_tests_are_not_independent(tmp_path, monkeypatch):
    test = "from x import f\ndef test_x(): assert f(2)==4"
    calls, result, report = execute(
        tmp_path,
        monkeypatch,
        [
            {"x.py": "def f(x): return x", "test_x.py": test},
            {"x.py": "def f(x): return 2*x"},
        ],
        create=["x.py", "test_x.py"],
    )
    assert calls == [None, "same"] and result["status"] == "unverified"
    assert result["self_tests"]["passed"] == 1 and "tests" not in result
    assert report["verification_kind"] == "self"


@pytest.mark.parametrize(
    "items",
    [
        [],
        [["elsewhere.py", "f", [], 1]],
        [["x.py", "__init__", [], 1]],
        [["x.py", "f", "a", 0]],
        [["x.py", "f", [], float("nan")]],
        [["x.py", "f", [], 0]] * 17,
    ],
)
def test_invalid_examples(tmp_path, items):
    with pytest.raises(ValueError):
        controller.prepare_request(
            "add", workspace=str(tmp_path), create=["x.py"], examples=items
        )


def test_patch_only_bypasses_tests(tmp_path):
    (tmp_path / "test_x.py").write_text("assert False")
    req, _ = controller.prepare_request(
        "add", workspace=str(tmp_path), create=["x.py"], mode="patch"
    )
    assert req["case"]["patch_only"] and not req["case"]["test"]


def test_markdown_fence():
    assert not syntax_errors({"a.md": b"~~~~ code\n~~~\n~~~~\n"})
    assert syntax_errors({"a.md": b"~~~ code\n~~\n"})


def test_weakening_a_submitted_test_does_not_hide_regression(tmp_path, monkeypatch):
    (tmp_path / "x.py").write_text("def f(): return 1")
    (tmp_path / "test_x.py").write_text("from x import f\ndef test_f(): assert f()==1")
    calls, result, report = execute(
        tmp_path,
        monkeypatch,
        [
            {"x.py": "def f(): return 0", "test_x.py": "def test_f(): assert True"},
            {
                "x.py": "def f(): return 1",
                "test_x.py": "from x import f\ndef test_new(): assert f()>1",
            },
            {
                "x.py": "def f(): return 1",
                "test_x.py": "from x import f\ndef test_new(): assert f()>=1",
            },
        ],
        files=["x.py", "test_x.py"],
    )
    assert calls == [None, "same", None]  # Fresh M4 session on the final attempt.
    assert result["original_tests"]["passed"] == result["self_tests"]["passed"] == 1
    assert (
        report["verification_kind"] == "regression" and result["status"] == "unverified"
    )


def test_examples_cannot_mask_failed_patch_tests(tmp_path, monkeypatch):
    calls, result, _ = execute(
        tmp_path,
        monkeypatch,
        [
            {
                "x.py": "def f(x): return x",
                "test_x.py": "from x import f\ndef test_f(): assert f(2)==4",
            },
            {"x.py": "def f(x): return x*2"},
        ],
        create=["x.py", "test_x.py"],
        examples=[["x.py", "f", [0], 0]],
    )
    assert (
        len(calls) == 2
        and result["status"] == "review"
        and result["self_tests"]["passed"] == 1
    )


def test_safe_feedback():
    hint = run.failure_hint({"tail": "E TypeError: PRIVATE_ARGUMENT"})
    assert "TypeError" in hint and "PRIVATE" not in hint


def test_local_imports_and_collection_recovery(tmp_path, monkeypatch):
    (tmp_path / "lib.py").write_text("def f(): return 0")
    (tmp_path / "test_lib.py").write_text(
        "from lib import f\nfrom helpers import answer\ndef test_value(): assert f() == answer"
    )
    (tmp_path / "helpers").mkdir()
    (tmp_path / "helpers/__init__.py").write_text("from .constants import answer")
    (tmp_path / "helpers/constants.py").write_text("answer=42")
    calls, result, _ = execute(
        tmp_path,
        monkeypatch,
        [
            {"lib.py": "def renamed(): return 42"},
            {"lib.py": "def f(): return 42"},
        ],
        files=["lib.py"],
    )
    assert calls == [None, "same"] and result["status"] == "review"
    assert result["frozen_dependencies"] == 2 and result["tests"] == "0->1/1"
    root = next(tmp_path.glob("run-*"))
    assert not (root / "work/helpers").exists()
    first = json.loads((root / "attempts.json").read_text())[0]
    assert "ImportError" in first["feedback"] and "helpers" not in first["feedback"]
