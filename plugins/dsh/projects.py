"""Project-independent job storage and bounded, immutable input snapshots."""

from pathlib import Path
import os
import re
from verification import validate_examples
import subprocess

JOBS = Path.home() / ".local/state/codex-dsh/jobs"
LIMIT = 2 * 1024 * 1024
SOURCE = set(
    """
.py .pyi .pyx .sh .bash .zsh .fish .ps1 .bat .cmd .cc .cpp .cxx .c .h .hh .hpp .hxx .cu .cuh .m .mm .s
.cmake .yml .yaml .conf .md .mdx .rst .toml .inc .ini .cfg .json .jsonc .json5 .xml .html .css .scss .sass .less
.js .jsx .ts .tsx .mjs .mts .cjs .cts .vue .svelte .astro .go .mod .rs .java .kt .kts .gradle .cs .csproj .fs
.scala .swift .dart .rb .php .lua .pl .pm .sql .graphql .proto .groovy .r .jl .zig .ex .exs .erl .hs .clj .tf
.txt .log .adoc .tex .bib .typ .diff .patch .mk .bzl .bazel .nix .vim .sol .v .sv .vhd .f90 .for .asm .gitattributes .gitignore
""".split()
)
SPECIAL = {
    "Makefile",
    "Dockerfile",
    "Containerfile",
    "CMakeLists.txt",
    "requirements.txt",
    "Justfile",
    "Gemfile",
    "Rakefile",
    "BUILD",
    "WORKSPACE",
    ".gitignore",
    ".editorconfig",
    ".gitattributes",
    "LICENSE",
    "README",
}


def resolve_job(name):
    if not re.fullmatch(r"run-[a-z0-9_-]{8}", name):
        raise ValueError("Invalid job ID")
    root = JOBS / name
    if root.is_dir() and not root.is_symlink():
        return root
    raise ValueError("Unknown job")


def check_path(name):
    p = Path(name)
    if (
        not name
        or p.is_absolute()
        or ".." in p.parts
        or str(p) != name
        or "\\" in name
        or name.startswith("-")
        or any(ord(c) < 32 for c in name)
        or any(
            part.lower()
            in {
                ".git",
                ".ssh",
                ".gnupg",
                ".aws",
                ".dsh",
                ".codex",
                "node_modules",
                "__pycache__",
            }
            or part.lower().startswith(".env")
            for part in p.parts
        )
        or re.search(
            r"(^|[./_-])(credentials?|secrets?|auth[.]json|id_rsa|private[._-]?key)([./_-]|$)",
            name,
            re.I,
        )
        or (
            p.suffix.lower() not in SOURCE
            and p.name not in SPECIAL
            and not (p.name.startswith("requirements-") and p.suffix == ".txt")
        )
    ):
        raise ValueError(
            "Expected a relative source or documentation path without private files"
        )


def git(directory, *args):
    return subprocess.check_output(
        ["git", "--literal-pathspecs", *args],
        cwd=directory,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        stderr=subprocess.DEVNULL,
        timeout=15,
    )


def revision(directory, ref):
    if ref == "WORKTREE":
        return ref
    if not isinstance(ref, str) or not ref or ref.startswith("-"):
        raise ValueError("Invalid Git revision")
    if git(directory, "rev-parse", "--show-prefix").strip():
        raise ValueError("Use a repository root for Git revisions")
    return (
        git(directory, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
        .decode()
        .strip()
    )


def source(directory, ref, name, remaining=LIMIT):
    check_path(name)
    if ref == "WORKTREE":
        path = directory / name
        if (
            path.resolve() != path
            or not path.is_file()
            or path.stat().st_size > remaining
        ):
            raise ValueError("Expected a bounded regular source file without symlinks")
        with path.open("rb") as f:
            data = f.read(remaining + 1)
    else:
        entry = git(directory, "ls-tree", "-z", ref, "--", name)
        if not entry.startswith((b"100644 blob ", b"100755 blob ")):
            raise ValueError("Expected a tracked regular file")
        oid = entry.split(b"\t", 1)[0].split()[2].decode()
        if int(git(directory, "cat-file", "-s", oid)) > remaining:
            raise ValueError("Source selection is too large")
        data = git(directory, "cat-file", "blob", oid)
    if len(data) > remaining or b"\0" in data:
        raise ValueError("Select only UTF-8 source files within the size limit")
    data.decode("utf-8")
    return data


def put(root, name, body):
    if Path(name).is_absolute() or ".." in Path(name).parts:
        raise ValueError("Invalid path")
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)


def _runtime(name):
    suffix = Path(name).suffix
    return "node" if suffix in {".js", ".mjs", ".cjs"} else suffix


def companion_tests(directory, files, excluded, remaining):
    """Pick only unambiguous local companions, keeping their contents verifier-only."""
    chosen = {}
    for path in map(Path, files):
        if path.suffix == ".py" and not (
            path.stem.startswith("test_")
            or path.stem.endswith("_test")
            or path.stem == "__init__"
        ):
            names = [f"test_{path.stem}.py", f"{path.stem}_test.py"]
        elif path.suffix in {".js", ".mjs", ".cjs"} and not path.stem.endswith(
            (".test", ".spec")
        ):
            names = [
                f"{path.stem}.{kind}{ext}"
                for kind in ("test", "spec")
                for ext in (".js", ".mjs", ".cjs")
            ]
        elif path.suffix in (
            ".c",
            ".cpp",
            ".cc",
            ".cxx",
            ".hpp",
            ".h",
            ".hh",
            ".hxx",
        ) and not (path.stem.startswith("test_") or path.stem.endswith("_test")):
            names = [
                name
                for ext in ((".c",) if path.suffix == ".c" else (".cpp", ".cc", ".cxx"))
                for name in (f"test_{path.stem}{ext}", f"{path.stem}_test{ext}")
            ]
        elif path.suffix == ".sh" and not (
            path.stem.startswith("test_") or path.stem.endswith("_test")
        ):
            names = [f"test_{path.stem}.sh", f"{path.stem}_test.sh"]
        elif (
            path.suffix == ".json"
            and len(files) == 1
            and not path.stem.endswith(".schema")
        ):
            names = [f"{path.stem}.schema.json"]
        elif path.suffix == ".java" and not path.stem.endswith("Test"):
            names = [f"{path.stem}Test.java"]
        else:
            continue
        folders = {
            path.parent,
            Path("test"),
            Path("tests"),
            Path("tests/unit"),
            Path("tests") / path.parent,
            Path("tests/unit") / path.parent,
            path.parent / "__tests__",
        }
        if path.parent.parts[:1] == ("src",) and len(path.parent.parts) > 1:
            rest = Path(*path.parent.parts[1:])
            folders |= {Path("tests") / rest, Path("tests/unit") / rest}
        if path.suffix == ".java" and path.parent.parts[:3] == (
            "src",
            "main",
            "java",
        ):
            folders.add(Path("src/test/java", *path.parent.parts[3:]))
        candidates = {
            str(parent / name) for parent in folders for name in names
        } - excluded
        matches = []
        for name in sorted(candidates):
            try:
                target = directory / name
                if target.resolve() == target and target.is_file():
                    check_path(name)
                    matches.append(name)
            except (ValueError, OSError, RuntimeError):
                continue
        if len(matches) != 1 or matches[0] in chosen:
            continue
        try:
            body = source(directory, "WORKTREE", matches[0], remaining)
        except (OSError, ValueError):
            continue
        chosen[matches[0]] = body
        remaining -= len(body)
        if len(chosen) + len(excluded) >= 40 or len(chosen) >= 6:
            break
    runtimes = {_runtime(name) for name in chosen}
    if len(runtimes) > 1 or (
        runtimes & {".java", ".cpp", ".cc", ".cxx", ".c"} and len(chosen) != 1
    ):
        return {}
    return chosen


def prepare(raw):
    """Resolve before spawning so a later checkout cannot redirect the job."""
    from project_tree import expand, validate_options

    case = dict(raw)
    validate_options(case)
    directory = Path(case.get("workspace") or "")
    if not directory.is_absolute() or not directory.is_dir():
        raise ValueError("File tasks require the current workspace's absolute path")
    directory = directory.resolve()
    case["workspace"] = str(directory)
    files = case.setdefault("files", [])
    create = case.setdefault("create", [])
    test = case.setdefault("test", "")
    support = case.setdefault("support", [])
    context = case.setdefault("context", [])
    select = case.setdefault("select", "")
    mode = case.get("mode", "auto")
    case["automatic"] = mode == "auto"
    if mode == "patch":
        if test or case.get("examples") is not None or case.get("build_target"):
            raise ValueError("Patch-only mode cannot request executable verification")
        case["patch_only"] = True
        case["explicit_skip"] = True
        mode = "edit"
    if mode == "auto":
        mode = "repair" if test and not create else "edit"
    if mode not in {"repair", "inspect", "edit"} or not (files or create):
        raise ValueError("Specify selected files or new files")
    if (
        (mode == "repair" and not test)
        or (mode == "inspect" and test)
        or (not test and (support or select))
        or (mode == "inspect" and create)
    ):
        raise ValueError(
            "Provide a test for repair. Inspection cannot test or create files"
        )
    paths = files + create + context + support + ([test] if test else [])
    if len(paths) > 40 or len(set(paths)) != len(paths) or len(select) > 512:
        raise ValueError("Select distinct files and keep the test separate")
    if test and (
        Path(test).suffix
        not in {
            ".py",
            ".js",
            ".mjs",
            ".cjs",
            ".c",
            ".cpp",
            ".cc",
            ".cxx",
            ".java",
            ".sh",
            ".json",
        }
        or (select and not test.endswith(".py"))
    ):
        raise ValueError(
            "Use a pytest module or Node test file, or a Java or C test, "
            "and reserve select for pytest"
        )
    if test.endswith(".json") and (
        not test.endswith(".schema.json")
        or len(files + create) != 1
        or not (files + create)[0].endswith(".json")
    ):
        raise ValueError("Use a .schema.json test with one JSON target")
    for name in paths:
        check_path(name)
        if any(str(p) in paths for p in Path(name).parents):
            raise ValueError("Overlapping paths")
    if (
        test
        and Path(test).suffix in {".c", ".cpp", ".cc", ".cxx", ".java"}
        and not any(Path(n).suffix == Path(test).suffix for n in files + create)
    ):
        raise ValueError(
            "Provide the corresponding source for an explicit Java or C test"
        )
    base = case.get("base", "WORKTREE")
    oracle = case.get("oracle", base)
    case["base"] = revision(directory, base)
    case["oracle"] = case["base"] if oracle == base else revision(directory, oracle)
    case["mode"] = mode
    contents = {}
    remaining = LIMIT
    for name in paths:
        if name in create:
            if (
                (directory / name).resolve() != directory / name
                or (directory / name).exists()
                or (
                    case["base"] != "WORKTREE"
                    and git(directory, "ls-tree", "-z", case["base"], "--", name)
                )
            ):
                raise ValueError("Create only missing regular source paths")
            continue
        ref = case["oracle"] if name == test or name in support else case["base"]
        contents[name] = source(directory, ref, name, remaining)
        remaining -= len(contents[name])
    if (
        mode == "edit"
        and not case.get("patch_only")
        and not (test or select or support or case.get("build_target"))
        and base == "WORKTREE"
        and (files or create)
        and len(paths) < 40
    ):
        matches = companion_tests(directory, files + create, set(paths), remaining)
        if matches and not (
            case.get("examples") and any(n.endswith(".sh") for n in matches)
        ):
            contents.update(matches)
            case["matched_tests"] = list(matches)
            case["test"] = case["matched_tests"][0]
            case["support"] = case["matched_tests"][1:]
    if (
        case["isolation"] == "snapshot"
        and case["base"] == case["oracle"] == "WORKTREE"
        and mode in {"edit", "repair"}
        and not case.get("patch_only")
        and (
            case["test"].endswith(".py")
            or (case.get("examples") and any(n.endswith(".py") for n in files + create))
            or any(
                n.endswith(".py")
                and (Path(n).name.startswith("test_") or n.endswith("_test.py"))
                for n in files + create
            )
        )
    ):
        from local_imports import dependencies

        extra = dependencies(
            directory,
            contents,
            set(paths) | set(contents),
            LIMIT - sum(map(len, contents.values())),
        )
        if extra:
            case["support"] = [*case["support"], *extra]
            case["local_imports"] = list(extra)
            contents.update(extra)
    if case["isolation"] == "project":
        contents = expand(case, directory, contents)
    validate_examples(case, contents)
    return case, contents


def freeze(root, case, contents):
    public = set(case["files"] + case["context"])
    executable = set(case.get("project", {}).get("executable", []))
    for name, data in contents.items():
        put(root / "snapshot", name, data)
        if name in executable:
            (root / "snapshot" / name).chmod(0o700)
        if name in public:
            put(root / "work", name, data)
    (root / "work").mkdir(exist_ok=True)
    for name in case["create"]:
        (root / "work" / name).parent.mkdir(parents=True, exist_ok=True)
