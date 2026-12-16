"""Exercise staged execution without model calls."""

from threading import Barrier

import pytest

from assignments import validate_members
from swarm import execute


def reply(child, text="ok"):
    return dict(code=0, session=child.name, reason="completed", summary=text)


def test_disjoint_writes_and_resume(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "a.py").write_text("before")
    (tmp_path / "private.py").touch()
    barrier = Barrier(2, timeout=5)
    members, _, _ = validate_members(
        [
            dict(task="review", stage=2),
            dict(task="edit", files=["a.py"]),
            dict(task="create", create=["b.py"]),
        ]
    )

    def worker(child, model, prompt, session):
        assert session == (child.name if repeat else None)
        directory = child / "work"
        assert not (directory / "private.py").exists()
        if child.name == "1":
            assert (child / "inspect.json").exists() and not (
                child / "task.json"
            ).exists()
            assert (directory / "a.py").read_text() == "one"
            assert (directory / "b.py").read_text() == "two"
            assert "both" in prompt
            return reply(child, "checked")
        barrier.wait()
        if not repeat:
            assert (directory / "a.py").read_text() == "before"
            assert not (directory / "b.py").exists()
        if child.name == "2":
            (directory / "a.py").write_text("one")
        else:
            (directory / "b.py").write_text("two")
        return reply(child, "both")

    for repeat in (False, True):
        row = execute(tmp_path, "test", "goal", members, worker)
        assert row["code"] == 0 and row["reviews"] == ["1 checked"]
        assert (work / "a.py").read_text() == "one"
        assert (work / "b.py").read_text() == "two"


@pytest.mark.parametrize(
    "case", ["rewrite", "symlink", "extra", "remove", "decision", "cancel", "timeout"]
)
def test_member_failure_keeps_original(tmp_path, case):
    work = tmp_path / "work"
    work.mkdir()
    (work / "file.py").write_text("old")
    members, _, _ = validate_members(
        [dict(task="edit", files=["file.py"]), dict(task="inspect", stage=2)]
    )

    def worker(child, model, prompt, session):
        path = child / "work/file.py"
        if child.name == "1":
            path.write_text("new")
        elif case == "rewrite":
            path.write_text("unapproved")
        elif case == "symlink":
            path.unlink()
            path.symlink_to(work / "file.py")
        elif case == "extra":
            (path.parent / "unexpected").touch()
        elif case == "remove":
            path.unlink()
        elif case == "decision":
            return reply(child, "NEEDS_CODEX choose API")
        elif case == "cancel":
            (tmp_path / "cancel").touch()
            assert (child / "cancel").exists()
        elif case == "timeout":
            return dict(code=124, reason="timeout")
        return reply(child)

    row = execute(tmp_path, "test", "goal", members, worker)
    assert row["code"] != 0 and (work / "file.py").read_text() == "old"
    if case == "decision":
        assert "choose API" in row["reason"]


def test_blind_review_catches_hidden_regression_and_retries_owner(
    tmp_path, monkeypatch
):
    import run
    import brief

    monkeypatch.setattr(run, "LAB", tmp_path)
    (tmp_path / "half.py").write_text("def half(n): return 0\n")
    (tmp_path / "other.py").write_text("x=0\n")
    (tmp_path / "test_math.py").write_text(
        "from half import half\ndef test_math(): assert half(4)==2\n"
    )
    members, files, _ = validate_members(
        [
            dict(task="halve", files=["half.py"]),
            dict(task="update x", files=["other.py"]),
            dict(task="verify truncation toward zero", stage=2),
        ]
    )
    calls = []

    def worker(child, model, prompt, session):
        calls.append((child.name, session))
        work = child / "work"
        assert not (work / "test_math.py").exists()
        if child.name == "3":
            assert "writer claim" not in prompt and "test_math" not in prompt
            if session is None:
                assert "n//2" in (work / "half.py").read_text()
                return reply(child, "FIX half.py | half(-3) returns -2, expected -1")
            assert "abs(n)" in (work / "half.py").read_text()
            return reply(child, "PASS")
        if child.name == "1":
            if session:
                assert "half(-3)" in prompt
            expr = "(abs(n)//2)*(-1 if n<0 else 1)" if session else "n//2"
            (work / "half.py").write_text("def half(n): return " + expr + "\n")
        else:
            (work / "other.py").write_text("x=1\n")
        return reply(child, "writer claim")

    monkeypatch.setattr(run, "worker", worker)
    case = dict(
        workspace=str(tmp_path),
        issue="integer arithmetic",
        files=files,
        members=members,
        blind_review=True,
        test="test_math.py",
    )
    run.run(case, run.MODELS[0])
    result = brief.brief(next(tmp_path.glob("run-*")))
    assert result["review"] == "PASS" and result["tests"] == "0->1/1"
    assert calls[2:] == [("3", None), ("1", "1"), ("3", "3")]
    assert "+def half(n): return (abs" in result["diff"] and "writer claim" not in str(
        result
    )


@pytest.mark.parametrize(
    "message",
    ["looks fine", "FIX other.py | issue", "PASS despite risks", "FIX a.py | "],
)
def test_require_explicit_in_scope_review(tmp_path, message):
    (tmp_path / "work").mkdir()
    members, _, _ = validate_members(
        [dict(task="add", create=["a.py"]), dict(task="verify", stage=2)]
    )

    def worker(child, model, prompt, session):
        if child.name == "1":
            (child / "work/a.py").write_text("x=2")
            return reply(child)
        return reply(child, message)

    row = execute(tmp_path, "test", "goal", members, worker, blind_review=True)
    assert row["code"] and "inconclusive" in row["reason"]
    assert not (tmp_path / "work/a.py").exists()
