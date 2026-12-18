import sys
import shutil
import pytest
import run
from portable import discover


def test_discovery():
    case = dict(mode="edit", files=["a.cpp"], create=[])
    for file, content, expected in [
        ("Makefile", b"check:\n\ttrue", "check"),
        ("CMakeLists.txt", b"add_test(NAME a COMMAND a)", "test"),
    ]:
        spec = case.copy()
        discover(spec, {file: content})
        assert spec["build_target"] == expected and spec["auto_build"]
    discover(case, {"Makefile": b"all:\n\tfalse"})
    assert not case.get("build_target")


@pytest.mark.parametrize("suffix", [".hpp", ".cpp", ".cc", ".cxx"])
def test_syntax(tmp_path, monkeypatch, suffix):
    monkeypatch.setattr(run, "LAB", tmp_path)
    name = "answer" + suffix
    case = dict(
        files=[],
        create=[name],
        test="",
        _snapshot=tmp_path,
        context=[],
        support=[],
        _compile=name,
    )
    assert (
        run.verify_step(case, {name: b"int answer(){return ; invalid }"})["code"] == 2
    )
    assert (
        run.verify_step(case, {name: b"#include <vector>\nint answer(){return 42;}"})[
            "code"
        ]
        == 0
    )


def test_cpp_oracle(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "LAB", tmp_path)
    case = dict(
        files=[],
        create=["main.cpp"],
        test="",
        _snapshot=tmp_path,
        context=[],
        support=[],
        examples=[["main.cpp", "main", [""], "42"]],
    )
    files = {"main.cpp": b"#include <iostream>\nint main(){std::cout<<42;}"}
    assert run.verify_step(case, files)["passed"] == 1
    case["examples"][0][-1] = "43"
    assert run.verify_step(case, files)["failed"] == 1


@pytest.mark.parametrize("cmake", [True, False])
def test_project_build(tmp_path, monkeypatch, cmake):
    if cmake and not shutil.which("cmake") and sys.platform != "darwin":
        pytest.skip("cmake not installed")
    monkeypatch.setattr(run, "LAB", tmp_path)
    case = dict(
        files=[],
        create=[],
        test="",
        _snapshot=tmp_path,
        context=[],
        support=[],
        build_target="test",
        cmake=cmake,
    )
    files = (
        {
            "CMakeLists.txt": b"cmake_minimum_required(VERSION 3.16)\nproject(example NONE)\nenable_testing()\nadd_test(NAME demo COMMAND /usr/bin/true)\n"
        }
        if cmake
        else {"Makefile": b"test:\n\ttrue\n"}
    )
    assert run.verify(case, files)["code"] == 0
    files = {k: v.replace(b"true", b"false") for k, v in files.items()}
    assert run.verify(case, files)["code"] != 0


def test_rewrite_and_model_switch(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(run, "LAB", tmp_path)
    calls = []

    def worker(root, model, prompt, session):
        calls.append((model, prompt, session))
        (root / "work" / "main.cpp").write_text(
            "int main(){invalid;}" if len(calls) < 3 else "int main(){}"
        )
        return dict(
            code=0,
            reason="completed",
            model=model,
            summary="done",
            session="m4" if len(calls) == 3 else "flash",
            steps=1,
            missing=0,
            usage={},
        )

    monkeypatch.setattr(run, "worker", worker)
    run.run(
        dict(
            workspace=str(tmp_path),
            issue="create",
            create=["main.cpp"],
            examples=[["main.cpp", "main", [""], ""]],
        ),
        run.MODELS[0],
    )
    job = next(tmp_path.glob("run-*"))
    assert [x[0] for x in calls] == [run.MODELS[0], run.MODELS[0], run.MODELS[1]]
    assert calls[1][1] != calls[0][1] and calls[2][2] is None
    assert json.loads((job / "summary.json").read_text())["status"] == "review"


def test_mixed_alias_return():
    import json
    from datetime import datetime, timezone
    import astra_usage

    stamp = datetime.now(timezone.utc)

    def event(t, **kw):
        return json.dumps(
            dict(timestamp=stamp.isoformat(), payload=dict(type=t, **kw))
        ).encode()

    def cost(n):
        u = dict(input_tokens=n, cached_input_tokens=0, output_tokens=1)
        return event("token_count", info=dict(last_token_usage=u, total_token_usage=u))

    a, b = "run-abcdefgh", "run-ijklmnop"

    def response(key, items):
        return [
            event("custom_tool_call", call_id=key, input="await helper()"),
            event(
                "custom_tool_call_output",
                call_id=key,
                output=[
                    dict(
                        type="text",
                        text=json.dumps(
                            dict(
                                result=json.dumps(
                                    [dict(id=j, status=status) for j, status in items]
                                )
                            )
                        ),
                    )
                ],
            ),
        ]

    def measure(lines):
        t = stamp.timestamp()
        return astra_usage.measure(
            [event("task_started"), *lines, event("task_complete")],
            t - 1,
            t + 1,
            {a: t, b: t},
        )

    start = [
        *response("x", [(a, "running"), (b, "running")]),
        cost(10),
        *response("y", [(a, "unverified"), (b, "running")]),
        cost(11),
    ]
    assert measure(start)["returned_turns"] == 0
    result = measure([*start, *response("z", [(b, "completed")]), cost(15)])
    assert result["returned_turns"] == 1 and result["after_tokens"] == 16


def test_legacy_snapshot_still_compiles(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(run, "LAB", tmp_path)
    case, contents = run.prepare(
        dict(mode="patch", issue="add", workspace=str(tmp_path), create=["a.cpp"])
    )
    assert case.pop("explicit_skip")
    root = tmp_path / "run-old"
    root.mkdir()
    run.freeze(root, case, contents)

    def worker(root, model, prompt, session):
        (root / "work" / "a.cpp").write_text("int x;")
        return dict(
            code=0,
            reason="completed",
            model=model,
            summary="done",
            session="flash",
            steps=1,
            missing=0,
            usage={},
        )

    monkeypatch.setattr(run, "worker", worker)
    run.run(case, run.MODELS[0], root=root)
    assert json.loads((root / "attempts.json").read_text())[0]["compile"] == 0
    assert json.loads((root / "summary.json").read_text())["status"] == "unverified"
