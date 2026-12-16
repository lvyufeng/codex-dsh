import json

import pytest

import brief
from checks import syntax_errors
import run


@pytest.mark.parametrize(
    "name,bad,good",
    [
        ("script.py", b"if True", b"raise Exception('never executed')"),
        ("config.json", b"[}", b"[1,2]"),
        ("script.sh", b"if ; then", b"exit 45"),
        ("lib.js", b"function =>", b"export const a=1"),
        ("lib.cjs", b"let =", b"throw new Error()"),
    ],
)
def test_parse_without_execution(name, bad, good):
    checked = []
    assert syntax_errors({name: bad}, checked) and checked == [name]
    assert not syntax_errors({name: good})


def test_repair_inside_single_job(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "LAB", tmp_path)
    src = tmp_path / "main.py"
    src.write_text("x=1\n")
    case = dict(issue="change x", workspace=str(tmp_path), files=["main.py"])
    calls = []

    def worker(root, model, prompt, session):
        calls.append((session, prompt))
        (root / "work/main.py").write_text(["x=\n", "x=2\n", "x=\n"][len(calls) - 1])
        return dict(
            code=0,
            reason="completed",
            model=model,
            session="valid",
            steps=1,
            missing=0,
            usage={"totalTokens": 3},
        )

    monkeypatch.setattr(run, "worker", worker)
    run.run(case, run.MODELS[0])
    root = next(tmp_path.glob("run-*"))
    assert len(calls) == 2 and calls[1][0] == "valid" and "syntax error" in calls[1][1]
    result = brief.brief(root)
    assert result["status"] == "unverified" and "+x=2" in result["diff"]
    with pytest.raises(SystemExit):
        run.run(
            json.loads((root / "task.json").read_text()),
            run.MODELS[0],
            root,
            revision="check x",
        )
    assert len(calls) == 3 and calls[2][0] == "valid"
    assert brief.brief(root)["previous_candidate"] == "candidate.patch"
    assert (root / "candidate.patch").read_text() == result[
        "diff"
    ] and src.read_text() == "x=1\n"


def test_green_edit(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "LAB", tmp_path)
    (tmp_path / "main.py").write_text("x=1\n")
    (tmp_path / "test_x.py").write_text(
        "def test_x():\n    import main\n    assert main.x==1\n"
    )

    def worker(root, model, prompt, session):
        (root / "work/main.py").write_text("x=1\ny=2\n")
        return dict(
            code=0,
            reason="completed",
            model=model,
            session="valid",
            steps=1,
            missing=0,
            usage={"totalTokens": 3},
        )

    monkeypatch.setattr(run, "worker", worker)
    run.run(
        dict(
            issue="add y",
            workspace=str(tmp_path),
            files=["main.py"],
            mode="edit",
            test="test_x.py",
        ),
        run.MODELS[0],
    )
    root = next(tmp_path.glob("run-*"))
    assert brief.brief(root)["status"] == "review"


@pytest.mark.parametrize("mode", ["auto", "edit"])
def test_companion_tests_run_locally(tmp_path, monkeypatch, mode):
    monkeypatch.setattr(run, "LAB", tmp_path)
    (tmp_path / "money.py").write_text("x=1\n")
    (tmp_path / "test_money.py").write_text(
        "from money import x\ndef test_money(): assert x==2, 'hidden-detail'\n"
    )

    def worker(root, model, prompt, session):
        assert (
            "hidden-detail" not in prompt and not (root / "work/test_money.py").exists()
        )
        (root / "work/money.py").write_text("x=2\n")
        return dict(
            model=model,
            reason="completed",
            code=0,
            session="ok",
            steps=1,
            missing=0,
            usage={},
        )

    monkeypatch.setattr(run, "worker", worker)
    run.run(
        dict(
            workspace=str(tmp_path),
            issue="fix money",
            files=["money.py"],
            mode=mode,
        ),
        run.MODELS[0],
    )
    result = brief.brief(next(tmp_path.glob("run-*")))
    assert result["tests"] == "0->1/1" and result["auto_tests"] == "test_money.py"


@pytest.mark.parametrize(
    "source,test",
    [
        ("src/pkg/x.py", "tests/unit/pkg/test_x.py"),
        ("x.js", "test/x.test.mjs"),
    ],
)
def test_mirrored_companion_tests(tmp_path, source, test):
    (tmp_path / source).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / source).write_text("x=1\n")
    (tmp_path / test).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / test).write_text("x=1\n")
    case = dict(workspace=str(tmp_path), files=[source])
    assert run.prepare(case)[0]["test"] == test
    assert run.prepare(dict(case, mode="edit"))[0]["test"] == test


@pytest.mark.parametrize("other", ["test_money.py", "tests/test_money.py"])
def test_companion_ambiguity_and_symlinks(tmp_path, other):
    (tmp_path / "money.py").write_text("x=1")
    (tmp_path / "tests").mkdir()
    (tmp_path / other).write_text("def test_x(): pass")
    case = dict(workspace=str(tmp_path), files=["money.py"])
    assert run.prepare(case)[0]["test"] == other
    assert run.prepare(dict(case, mode="edit"))[0]["test"] == other
    assert not run.prepare(dict(case, mode="inspect"))[0]["test"]
    for name in ("test_money.py", "tests/test_money.py"):
        (tmp_path / name).touch()
    assert not run.prepare(case)[0]["test"]
    assert not run.prepare(dict(case, mode="edit"))[0]["test"]
    for name in ("test_money.py", "tests/test_money.py"):
        (tmp_path / name).unlink()
    (tmp_path / other).symlink_to(tmp_path / "money.py")
    assert not run.prepare(case)[0]["test"]
    assert not run.prepare(dict(case, mode="edit"))[0]["test"]


@pytest.mark.parametrize("test", ["", "test_money.py"])
def test_create_retries_previously_uncollectable_tests(tmp_path, monkeypatch, test):
    monkeypatch.setattr(run, "LAB", tmp_path)
    (tmp_path / "test_money.py").write_text(
        "from money import x\ndef test_exact(): assert x==2\n"
    )

    def worker(root, model, prompt, session):
        assert "test_exact" not in prompt
        (root / "work/money.py").write_text("x=2\n")
        return dict(
            code=0,
            model=model,
            session="ok",
            steps=1,
            missing=0,
            reason="completed",
            usage={},
        )

    monkeypatch.setattr(run, "worker", worker)
    run.run(
        dict(
            workspace=str(tmp_path), create=["money.py"], issue="implement", test=test
        ),
        run.MODELS[0],
    )
    result = brief.brief(next(tmp_path.glob("run-*")))
    assert result["status"] == "review" and result["tests"] == "?->1/1"
    assert not (tmp_path / "money.py").exists()
    assert (
        run.prepare(dict(workspace=str(tmp_path), create=["money.py"], mode="edit"))[0][
            "test"
        ]
        == "test_money.py"
    )
