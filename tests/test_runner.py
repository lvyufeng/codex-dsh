import json
from pathlib import Path

import pytest
import run

FILE = "main.py"


@pytest.fixture
def case(tmp_path, monkeypatch):
    repo = tmp_path / "project"
    repo.mkdir()
    (repo / FILE).write_text("x = 1\n")
    (repo / "test_main.py").write_text(
        "from main import x\n\ndef test_x():\n    assert x == 2\n"
    )
    monkeypatch.setattr(run, "LAB", tmp_path)
    return dict(
        issue="set x to 2", workspace=str(repo), files=[FILE], test="test_main.py"
    )


@pytest.fixture
def runner(tmp_path, monkeypatch, case):
    def execute(events, results, expected="review"):
        calls = []

        def worker(root, model, prompt, session):
            calls.append((model, session))
            event = events.pop(0)
            if event == "extra":
                (root / "work" / "bad").touch()
            if event == "edit":
                (root / "work" / FILE).write_text("new\n")
            return dict(
                code=int(event == "error"),
                reason="completed" if event != "error" else "error",
                session="abc",
                usage={"totalTokens": 20},
                steps=1,
                missing=0,
            )

        def verify(case, files):
            failures = results.pop(0)
            return dict(
                code=int(bool(failures)),
                passed=3 - failures,
                failed=failures,
                tail=f"{failures} failures",
            )

        monkeypatch.setattr(run, "worker", worker)
        monkeypatch.setattr(run, "verify", verify)
        if expected == "review":
            run.run(case, run.MODELS[0])
        else:
            with pytest.raises(SystemExit):
                run.run(case, run.MODELS[0])
        root = next(tmp_path.glob("run-*"))
        if expected == "blocked":
            assert not calls
        else:
            assert json.loads((root / "summary.json").read_text())["status"] == expected
            assert (root / "candidate.patch").exists() == (expected == "review")
        return calls

    return execute


def test_no_reproduction(runner):
    runner([], [0], "blocked")


def test_retry_same_session(runner):
    assert runner(["edit", "edit"], [2, 1, 0]) == [
        (run.MODELS[0], None),
        (run.MODELS[0], "abc"),
    ]


def test_retry_limit(runner):
    assert len(runner(["edit"] * 3, [3, 2, 1, 2], "escalate")) == 3


def test_stuck(runner):
    assert runner(["edit"] * 3, [3, 1, 1, 1], "escalate") == [
        (run.MODELS[0], None),
        (run.MODELS[0], "abc"),
        (run.MODELS[1], None),
    ]


def test_fallback(runner):
    assert runner(["error", "edit"], [1, 0]) == [
        (run.MODELS[0], None),
        (run.MODELS[1], None),
    ]


def test_scope(runner):
    runner(["extra"], [1], "escalate")


def test_sandbox(case):
    data = dict(case, _snapshot=Path(case["workspace"]), support=[], context=[])
    assert run.verify(data, {FILE: b"x = 1\n"})["failed"] == 1
    assert run.verify(data, {FILE: b"x = 2\n"})["passed"] == 1


def test_feedback():
    text = (
        "E   AssertionError: expected None\n"
        + ("FAILED tests/test_x.py::test_error\n" * 80)
        + "2 failed in 0.08s"
    )
    assert "expected None" in run.diagnostics(text)
    assert len(run.diagnostics(text)) <= 1800
    assert run.signature(text) == run.signature(text.replace("0.08s", "0.12s"))
