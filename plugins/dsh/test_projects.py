"""Cross-project isolation, immutable evidence, and generic patch handling."""

import subprocess

import pytest

import projects
import run


def test_no_default_repository():
    with pytest.raises(ValueError):
        projects.prepare({"files": ["main.py"]})


@pytest.mark.parametrize(
    "name",
    [
        "../main.py",
        "/tmp/main.py",
        "name/../x.js",
        ".env.local",
        "keys/private-key.json",
        ".git/config",
        "weights.ckpt",
        "secret.yaml",
        "data.csv",
    ],
)
def test_reject_unsupported_path(name):
    with pytest.raises(ValueError):
        projects.check_path(name)


def test_working_snapshot(tmp_path):
    name = "nested/one.rs"
    repo = tmp_path / "first"
    projects.put(repo, name, b"fn main() {}")
    case, contents = projects.prepare(dict(workspace=str(repo), files=[name]))
    projects.put(repo, name, b"second")
    root = tmp_path / "out"
    projects.freeze(root, case, contents)
    assert (root / "work" / name).read_bytes() == b"fn main() {}"
    assert (root / "snapshot" / name).read_bytes() == b"fn main() {}"
    (repo / "link.rs").symlink_to(repo / name)
    with pytest.raises(ValueError):
        projects.prepare(dict(workspace=str(repo), files=["link.rs"]))


def test_node_verifier(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "LAB", tmp_path)
    (tmp_path / "spec.cjs").write_text(
        "require('node:test')('sum',()=>require('node:assert').equal(require('./add.cjs')(2,3),5))"
    )
    case = dict(_snapshot=tmp_path, test="spec.cjs", support=[], context=[])
    red = run.verify(case, {"add.cjs": b"module.exports=(a,b)=>a-b"})
    green = run.verify(case, {"add.cjs": b"module.exports=(a,b)=>a+b"})
    assert red["code"] == red["failed"] == 1, red
    assert green["code"] == 0 and green["passed"] == 1, green


def test_new_file_and_missing_final_newline(tmp_path):
    original = {"file.md": b"before"}
    after = {"file.md": b"after", "new.ts": b"const a=1;\n"}
    diff = run.make_patch(original, after)
    (tmp_path / "file.md").write_bytes(original["file.md"])
    subprocess.run(
        ["git", "apply", "-"], cwd=tmp_path, input=diff, text=True, check=True
    )
    for path, data in after.items():
        assert (tmp_path / path).read_bytes() == data


def test_tampered_context(tmp_path, monkeypatch):
    repo = tmp_path / "source"
    projects.put(repo, "main.ts", b"old")
    projects.put(repo, "guide.md", b"keep")
    monkeypatch.setattr(run, "LAB", tmp_path)

    def fake(root, *args):
        projects.put(root / "work", "main.ts", b"new")
        projects.put(root / "work", "guide.md", b"oops")
        return dict(
            code=0,
            reason="completed",
            model="fixture",
            usage={"totalTokens": 1},
            steps=1,
            missing=0,
        )

    monkeypatch.setattr(run, "worker", fake)
    with pytest.raises(SystemExit):
        run.run(
            dict(
                workspace=str(repo),
                files=["main.ts"],
                context=["guide.md"],
                issue="edit",
            ),
            run.MODELS[0],
        )
    assert not list(tmp_path.glob("run-*/candidate.patch"))
    assert (repo / "main.ts").read_bytes() == b"old"
