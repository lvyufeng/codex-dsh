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
