"""Offline acceptance fixtures for evidence and environment recovery."""

import json
import pytest
import run
from checks import syntax_errors
from projects import prepare


def fixture(tmp_path, monkeypatch, **kwargs):
    monkeypatch.setattr(run, "LAB", tmp_path)
    case, _ = prepare(dict(workspace=str(tmp_path), issue="fixture", **kwargs))
    return dict(case, _snapshot=tmp_path)


def test_targeted_feedback(tmp_path, monkeypatch):
    case = fixture(
        tmp_path,
        monkeypatch,
        create=["main.py"],
        examples=[
            ["main.py", "calc", ["PRIVATE"], 7],
            ["main.py", "calc", ["OTHER"], 12],
        ],
    )
    result = run.verify(case, {"main.py": b"def calc(x): return 7"})
    hint = run.failure_hint(result)
    assert (
        result["failed"] == 1
        and "Case #2 main.py::calc" in hint
        and "higher" not in hint
        and "lower" in hint
    )
    assert "PRIVATE" not in hint and "OTHER" not in hint and "12" not in hint


def test_import_rerun_from_snapshot(tmp_path, monkeypatch):
    (tmp_path / "test_calc.py").write_text(
        "from calc import value\ndef test_value(): assert value==3"
    )
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib/helper.py").write_text("value=3")
    case = fixture(
        tmp_path,
        monkeypatch,
        create=["calc.py"],
        support=["lib/helper.py"],
        test="test_calc.py",
    )
    result = run.verify(case, {"calc.py": b"from helper import value"})
    assert result.get("environment_retry") and result["passed"] == 1


def test_missing_module_blocks_rewrite(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "LAB", tmp_path)
    (tmp_path / "test_calc.py").write_text(
        "from calc import value\ndef test_value(): assert value==3"
    )
    calls = []

    def worker(root, model, prompt, session):
        calls.append(prompt)
        (root / "work/calc.py").write_text("import absent_dependency_123\nvalue=3")
        return dict(
            code=0,
            reason="completed",
            model=model,
            summary="done",
            session="x",
            steps=1,
            missing=0,
            usage={},
        )

    monkeypatch.setattr(run, "worker", worker)
    with pytest.raises(SystemExit):
        run.run(
            dict(workspace=str(tmp_path), issue="create", create=["calc.py"]),
            run.MODELS[0],
        )
    assert len(calls) == 1
    root = next(tmp_path.glob("run-*"))
    assert (
        "dependency unavailable"
        in json.loads((root / "summary.json").read_text())["stop"]
    )


def test_shell_stdin(tmp_path, monkeypatch):
    case = fixture(
        tmp_path,
        monkeypatch,
        create=["echo.sh"],
        examples=[["echo.sh", "main", ["PRIVATE\n"], "PRIVATE\n"]],
    )
    assert run.verify(case, {"echo.sh": b'read -r x; echo "$x"'})["passed"] == 1
    result = run.verify(case, {"echo.sh": b"echo wrong"})
    assert result["failed"] and "PRIVATE" not in result["tail"]


def test_bash_mock(tmp_path, monkeypatch):
    (tmp_path / "test_user.sh").write_text(
        'function whoami(){ echo synthetic; }\nsource ./user.sh\n[[ "$user" = synthetic ]]'
    )
    case = fixture(tmp_path, monkeypatch, create=["user.sh"])
    assert case["test"] == "test_user.sh"
    assert run.verify(case, {"user.sh": b"user=bad"})["failed"] == 1
    assert run.verify(case, {"user.sh": b"user=$(whoami)"})["passed"] == 1


def test_schema(tmp_path, monkeypatch):
    schema = tmp_path / "settings.schema.json"
    schema.write_text('{"type":"object","required":["port"]}')
    case = fixture(tmp_path, monkeypatch, create=["settings.json"])
    assert case["test"] == schema.name
    assert run.verify(case, {"settings.json": b"{}"})["failed"] == 1
    assert run.verify(case, {"settings.json": b'{"port":2}'})["passed"] == 1
    schema.write_text('{"$ref":"https://invalid.example/test"}')
    assert run.verify(case, {"settings.json": b"{}"})["code"] == 125


@pytest.mark.parametrize(
    "name,body",
    [
        ("a.yml", b"key: ["),
        ("a.yaml", b"key: 1\nkey: 2"),
        ("a.json", b'{"k":0,"k":1}'),
        ("a.md", b"# A\n[bad](#missing)"),
    ],
)
def test_static(name, body):
    assert syntax_errors({name: body})


def test_local_references():
    from checks import reference_errors

    files = {
        "a.md": b"[go](b.md#title)",
        "b.md": b"# Title",
        "x.json": b'{"$ref":"y.json#/key"}',
        "y.json": b'{"key":1}',
    }
    assert not reference_errors(files, files)
    files.update({"b.md": b"# Gone", "y.json": b"{}"})
    assert len(reference_errors(files, files)) == 2


def test_rework_evidence_to_m4(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "LAB", tmp_path)
    calls = []

    def worker(root, model, prompt, session):
        calls.append((model, prompt, session))
        value = 12 if len(calls) == 3 else 7
        (root / "work/main.py").write_text(f"def calc(x): return {value}")
        return dict(
            code=0,
            reason="completed",
            model=model,
            summary="done",
            session="flash" if len(calls) < 3 else "m4",
            steps=1,
            missing=0,
            usage={},
        )

    monkeypatch.setattr(run, "worker", worker)
    run.run(
        dict(
            workspace=str(tmp_path),
            issue="create",
            create=["main.py"],
            examples=[["main.py", "calc", ["CONFIDENTIAL"], 12]],
        ),
        run.MODELS[0],
    )
    assert len(calls) == 3 and calls[-1][0] == run.MODELS[1] and calls[-1][2] is None
    for _, prompt, _ in calls[1:]:
        assert (
            "CONFIDENTIAL" not in prompt
            and "Case #1 main.py::calc" in prompt
            and "lower" in prompt
        )
    assert "Same failure" in calls[-1][1]
    root = next(tmp_path.glob("run-*"))
    assert json.loads((root / "summary.json").read_text())["status"] == "review"


def test_frozen_cpp_header(tmp_path, monkeypatch):
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor/value.hpp").write_text("constexpr int value = 4;")
    case = fixture(
        tmp_path,
        monkeypatch,
        create=["answer.cpp"],
        context=["vendor/value.hpp"],
        examples=[["answer.cpp", "main", [""], ""]],
    )
    result = run.verify(
        case, {"answer.cpp": b'#include "value.hpp"\nint main(){return value!=4;}'}
    )
    assert result["code"] == 0 and result["passed"] == 1


@pytest.mark.parametrize("directory", ["local", "/local", "../local", "link"])
def test_literal_imports(tmp_path, directory):
    from local_imports import dependencies

    (tmp_path / "local").mkdir()
    (tmp_path / "local/answer.py").write_bytes(b"answer=42")
    (tmp_path / "link").symlink_to(tmp_path / "local")
    code = f'import importlib,sys\nsys.path.insert(0,"{directory}")\nimportlib.import_module("answer")'
    result = dependencies(tmp_path, {"test_calc.py": code.encode()}, set(), 100)
    assert result == ({"local/answer.py": b"answer=42"} if directory == "local" else {})


def test_workflow_yaml():
    assert not syntax_errors(
        {"a.yml": b"on: push\njobs:\n  build:\n    runs-on: ubuntu-latest"}
    )
