import projects


def _prepare(ws, mode="edit"):
    return projects.prepare(
        {
            "workspace": str(ws),
            "issue": "fix",
            "files": ["main.py"],
            "mode": mode,
        }
    )


def _repo(base, files):
    ws = base / "repo"
    ws.mkdir()
    for name, text in files.items():
        (ws / name).write_text(text)
    return ws


def test_edit_freezes_only_companion_and_local_imports(tmp_path):
    ws = _repo(
        tmp_path,
        {
            "main.py": "X=1\n",
            "test_main.py": "import helper\nimport linked\n",
            "helper.py": "import leaf\n",
            "leaf.py": "V=1\n",
            "real.py": "V=9\n",
            "unrelated.py": "V=0\n",
        },
    )
    (ws / "linked.py").symlink_to("real.py")
    (ws / "main_test.py").symlink_to("real.py")
    case, contents = _prepare(ws)
    (ws / "helper.py").write_text("V=2\n")
    job = tmp_path / "job"
    projects.freeze(job, case, contents)
    snap, work = job / "snapshot", job / "work"
    assert (work / "main.py").is_file()
    for name in ("test_main.py", "helper.py", "leaf.py"):
        assert (snap / name).is_file() and not (work / name).exists()
    assert (snap / "helper.py").read_text() == "import leaf\n"
    for name in ("linked.py", "real.py", "main_test.py", "unrelated.py"):
        assert not (snap / name).exists() and not (work / name).exists()


def test_patch_only_does_not_include_companion_or_imports(tmp_path):
    ws = _repo(
        tmp_path,
        {
            "main.py": "X=1\n",
            "test_main.py": "import helper\n",
            "helper.py": "import leaf\n",
            "leaf.py": "V=1\n",
        },
    )
    case, contents = _prepare(ws, "patch")
    job = tmp_path / "job"
    projects.freeze(job, case, contents)
    assert (job / "work/main.py").is_file()
    for name in ("test_main.py", "helper.py", "leaf.py"):
        assert not (job / "snapshot" / name).exists()
        assert not (job / "work" / name).exists()


def test_ambiguous_modules_and_stdlib_are_not_selected(tmp_path):
    ws = _repo(
        tmp_path,
        {
            "main.py": "X=1",
            "test_main.py": "import helper\nimport json",
            "helper.py": "X=2",
            "json.py": "X=3",
        },
    )
    (ws / "src").mkdir()
    (ws / "src/helper.py").write_text("X=4")
    _, contents = _prepare(ws)
    assert set(contents) == {"main.py", "test_main.py"}


def test_import_cycle_and_snapshot_bounds(tmp_path):
    from local_imports import dependencies

    ws = _repo(tmp_path, {"a.py": "import b", "b.py": "import a"})
    selected = {"a.py": b"import b"}
    assert dependencies(ws, selected, set(selected), 8) == {"b.py": b"import a"}
    assert not dependencies(ws, selected, set(selected), 7)
    assert not dependencies(ws, selected, {f"x{i}.py" for i in range(39)}, 200)
