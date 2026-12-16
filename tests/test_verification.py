"""Check behavior using offline workers and the production isolated verifier."""

import json

import pytest
import brief
import controller
from checks import syntax_errors
import run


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
