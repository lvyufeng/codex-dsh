"""Checks use the real sandbox and small synthetic code only."""

import json
from pathlib import Path
import sys

import pytest

import brief
from native_checks import IMAGE
import run


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux sandbox")
JAVA = pytest.mark.skipif(
    not Path("/usr/bin/javac").is_file() and not IMAGE.exists(),
    reason="No isolated JDK",
)


def exercise(tmp_path, monkeypatch, bodies, **case):
    monkeypatch.setattr(run, "LAB", tmp_path)
    calls = []

    def worker(root, model, prompt, session):
        assert not list((root / "work").rglob("*Test.java"))
        assert not list((root / "work").rglob("test_*.c"))
        calls.append(session)
        for name, data in bodies[len(calls) - 1].items():
            (root / "work" / name).write_text(data)
        return dict(
            code=0,
            reason="completed",
            model=model,
            summary="done",
            session="worker",
            steps=1,
            missing=0,
            usage={},
        )

    monkeypatch.setattr(run, "worker", worker)
    run.run(dict(workspace=str(tmp_path), issue="fix", **case), run.MODELS[0])
    job = next(tmp_path.glob("run-*"))
    return brief.brief(job), calls


def test_c_companion(tmp_path, monkeypatch):
    (tmp_path / "square.c").write_text("int square(int i){return i;}")
    (tmp_path / "test_square.c").write_text(
        "int square(int); int main(void){return square(3)!=9;}"
    )
    r, _ = exercise(
        tmp_path,
        monkeypatch,
        [{"square.c": "int square(int i){return i*i;}"}],
        files=["square.c"],
    )
    assert r["tests"] == "0->1/1" and r["status"] == "review"


@JAVA
def test_java_frozen_assertions(tmp_path, monkeypatch):
    (tmp_path / "Calc.java").write_text(
        "package pkg; public class Calc {static int f(){return 3;}}"
    )
    (tmp_path / "CalcTest.java").write_text(
        "package pkg; public class CalcTest { public static void main(String[] a){assert Calc.f()==4;}}"
    )
    r, _ = exercise(
        tmp_path,
        monkeypatch,
        [{"Calc.java": "package pkg; public class Calc {static int f(){return 4;}}"}],
        files=["Calc.java"],
    )
    assert r["tests"] == "0->1/1" and r["status"] == "review"


@pytest.mark.parametrize(
    "name,body",
    [
        (
            "main.c",
            '#include <stdio.h>\nint main(void){int x;scanf("%d",&x);printf("%d",x*2);}',
        ),
        pytest.param(
            "Twice.java",
            "public class Twice {public static void main(String[] a){System.out.print(new java.util.Scanner(System.in).nextInt()*2);}}",
            marks=JAVA,
        ),
    ],
)
def test_program_examples_and_retry(tmp_path, monkeypatch, name, body):
    r, calls = exercise(
        tmp_path,
        monkeypatch,
        [{name: body.replace("*2", "*1")}, {name: body}],
        create=[name],
        examples=[[name, "main", ["4"], "8"], [name, "main", ["-1"], "-2"]],
    )
    assert (
        r["tests"] == "?->2/2" and r["status"] == "review" and calls == [None, "worker"]
    )
    assert not (tmp_path / name).exists()


def test_compile_only_not_accepted(tmp_path, monkeypatch):
    r, calls = exercise(
        tmp_path,
        monkeypatch,
        [{"x.c": "int oops("}, {"x.c": "int f(){return 1;}"}],
        create=["x.c"],
    )
    assert (
        r["status"] == "unverified"
        and r["compile"] == "PASS"
        and calls == [None, "worker"]
    )


def test_native_program_denies_ambiguous_input(tmp_path):
    for items in (
        [["x.c", "main", ["a"], 3]],
        [["x.c", "other", ["a"], "3"]],
        [["x.c", "main", ["a"], "3"]] * 5,
    ):
        with pytest.raises(ValueError):
            run.prepare(dict(workspace=str(tmp_path), create=["x.c"], examples=items))


def test_compiler_failure_never_proves_red(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "LAB", tmp_path)
    (tmp_path / "x.c").write_text("broken(")
    (tmp_path / "t.c").write_text("int main(){return 0;}")
    with pytest.raises(SystemExit):
        run.run(
            dict(
                workspace=str(tmp_path),
                issue="fix",
                mode="repair",
                files=["x.c"],
                test="t.c",
            ),
            run.MODELS[0],
        )
    assert (
        json.loads(next(tmp_path.glob("run-*/summary.json")).read_text())["status"]
        == "blocked"
    )
