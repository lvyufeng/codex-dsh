import subprocess

from project_tree import read_tree


def _git(root, *args):
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


def test_read_tree_worktree_and_commit(tmp_path):
    _git(tmp_path, "init")
    (tmp_path / "lib").mkdir()
    makefile = b"all:\n\t@true\n"
    earlier = b"x = 1\n"
    current = b"x = 2\n"
    (tmp_path / "Makefile").write_bytes(makefile)
    (tmp_path / "lib" / "example.py").write_bytes(earlier)
    (tmp_path / ".env").write_bytes(b"SECRET=1\n")
    (tmp_path / "binary.py").write_bytes(b"bin\x00ary")
    (tmp_path / "link.py").symlink_to("lib/example.py")
    _git(tmp_path, "add", "lib/example.py", "Makefile", ".env", "link.py", "binary.py")
    _git(
        tmp_path,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-m",
        "initial",
    )
    head = _git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "lib" / "example.py").write_bytes(current)
    (tmp_path / "untracked.py").write_bytes(b"x = 3\n")
    expected = {"Makefile": makefile, "lib/example.py": current}
    assert read_tree(tmp_path, "WORKTREE") == expected
    expected["lib/example.py"] = earlier
    assert read_tree(tmp_path, head) == expected


def fixture(tmp_path):
    repo = tmp_path / "example"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "main.py").write_text("x=0\n")
    (repo / "util.py").write_text("expected=2\n")
    (repo / "test_main.py").write_text(
        "import main, util\ndef test_x(): assert main.x==util.expected\n"
    )
    (repo / "Makefile").write_text(
        "check:\n\t@python3 -B -c 'import main,util; assert main.x==util.expected'\n\t@touch built\n"
    )
    _git(repo, "add", ".")
    _git(
        repo,
        "-c",
        "user.name=Example",
        "-c",
        "user.email=a@example.com",
        "commit",
        "-qm",
        "sample",
    )
    return repo


def test_isolated_verification_and_scope(tmp_path, monkeypatch):
    import run
    from projects import prepare, freeze

    repo = fixture(tmp_path)
    monkeypatch.setattr(run, "LAB", tmp_path)
    req = dict(
        workspace=str(repo),
        files=["main.py"],
        test="test_main.py",
        isolation="project",
        build_target="check",
    )
    case, contents = prepare(req)
    root = tmp_path / "job"
    freeze(root, case, contents)
    assert set(p.name for p in (root / "work").iterdir()) == {"main.py"}
    assert "util.py" in contents and "Makefile" in contents
    case["_snapshot"] = root / "snapshot"
    (repo / "util.py").write_text("expected=3\n")
    assert run.verify(case, {"main.py": b"x=0\n"})["failed"] == 2
    green = run.verify(case, {"main.py": b"x=2\n"})
    assert green["passed"] == 2 and green["code"] == 0, green
    assert not (repo / "built").exists() and not (root / "snapshot/built").exists()
    case, _ = prepare(dict(req, share_project=True))
    assert "util.py" in case["context"] and "test_main.py" not in case["context"]


def test_reject_unscoped_options(tmp_path):
    import pytest
    from projects import prepare

    req = dict(workspace=str(tmp_path), files=["lib.py"])
    for fields in (
        dict(isolation="bad"),
        dict(share_project=True),
        dict(build_target="check"),
        dict(isolation="project", build_target="check && true"),
    ):
        with pytest.raises(ValueError):
            prepare(dict(req, **fields))
