"""Freeze Git source trees for local verification and editable detached checkouts."""

import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from projects import check_path, git, put, revision, source

PROJECT_LIMIT = 128 * 1024 * 1024
FILE_LIMIT = 12000


def read_tree(directory, ref, metadata=None):
    """Return eligible tracked code. Do not run checkout filters or follow links."""
    if git(directory, "rev-parse", "--show-prefix").strip():
        raise ValueError("Project isolation requires a Git repository root")
    live = ref == "WORKTREE"
    records = (
        git(directory, "ls-files", "--stage", "-z")
        if live
        else git(directory, "ls-tree", "-rlz", ref)
    )
    selected = []
    modes = []
    omitted = 0
    for record in records.split(b"\0"):
        if not record:
            continue
        header, raw = record.split(b"\t", 1)
        fields = header.split()
        if live and fields[2] != b"0":
            raise ValueError("Resolve unmerged files before freezing a project")
        try:
            name = raw.decode()
            check_path(name)
        except ValueError:
            omitted += 1
            continue
        if fields[0] not in (b"100644", b"100755"):
            omitted += 1
            continue
        if live:
            path = directory / name
            if path.resolve() != path or not path.is_file():
                omitted += 1
                continue
            size = path.stat().st_size
        else:
            size = int(fields[3])
        selected.append((name, fields[2], size))
        if fields[0] == b"100755":
            modes.append(name)
    if len(selected) > FILE_LIMIT or sum(row[2] for row in selected) > PROJECT_LIMIT:
        raise ValueError(
            "Project exceeds 12000 files or 128 MiB. Use selected snapshots."
        )
    data = {}
    if not live:
        raw = subprocess.run(
            ["git", "cat-file", "--batch"],
            input=b"".join(oid + b"\n" for _, oid, _ in selected),
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            cwd=directory,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=45,
        ).stdout
        stream = io.BytesIO(raw)
    for name, oid, size in selected:
        try:
            if live:
                body = source(directory, ref, name, size)
            else:
                if stream.readline().split() != [oid, b"blob", str(size).encode()]:
                    raise RuntimeError("Git blob metadata changed")
                body = stream.read(size)
                if len(body) != size or stream.read(1) != b"\n":
                    raise RuntimeError("Incomplete project snapshot")
                if b"\0" in body:
                    raise ValueError("binary")
                body.decode()
        except ValueError:
            omitted += 1
            continue
        if body.startswith(b"version https://git-lfs.github.com/spec/"):
            omitted += 1
            continue
        data[name] = body
    if metadata is not None:
        metadata.update(executable=sorted(set(modes) & data.keys()), omitted=omitted)
    return data


def expand(case, directory, contents):
    meta = {
        "commit": revision(directory, "HEAD")
        if case["base"] == "WORKTREE"
        else case["base"]
    }
    tree = read_tree(directory, case["base"], meta)
    for name in list(tree):
        if any(str(parent) in tree for parent in Path(name).parents):
            raise ValueError("Conflicting project paths")
    tree.update(contents)
    if any(
        str(parent) in tree for name in case["create"] for parent in Path(name).parents
    ) or any(
        parent.as_posix() in case["create"]
        for name in tree
        for parent in Path(name).parents
    ):
        raise ValueError("Create path conflicts with tracked project files")
    meta["count"] = len(tree)
    case["project"] = meta
    if case.get("build_target") and "Makefile" not in tree:
        raise ValueError("Project build requires a tracked Makefile")
    if case.get("share_project"):
        hidden = set(case["files"] + case["support"] + [case["test"]])
        case["context"] = sorted(tree.keys() - hidden)
    return tree


def populate(snapshot, root, case):
    """Rebuild from the pinned snapshot, never from a later working copy."""
    if not case.get("project"):
        return
    shutil.copytree(snapshot, root, dirs_exist_ok=True)


def fingerprint(path):
    h = hashlib.sha256()
    for item in sorted(path.rglob("*")):
        if item == path / ".git":
            continue
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise ValueError("Unexpected checkout contents")
        if item.is_file():
            h.update(os.fsencode(item.relative_to(path)) + b"\0")
            h.update(str(item.stat().st_mode).encode())
            h.update(hashlib.sha256(item.read_bytes()).digest())
    return h.hexdigest()


def checkout(root, case, candidate):
    """Publish only a successful candidate. Never replace a user's checkout edits."""
    directory = Path(case["workspace"])
    head = case["project"]["commit"]
    path = Path.home() / ".codex/worktrees" / ("dsh-" + root.name) / directory.name
    marker = root / "checkout.json"
    if marker.exists():
        prev = json.loads(marker.read_text())
        if (
            prev["path"] != str(path)
            or path.resolve() != path
            or git(
                path, "diff", "--cached", "--name-only", "--no-ext-diff", head
            ).strip()
            or revision(path, "HEAD") != head
            or git(path, "branch", "--show-current").strip()
            or prev["digest"] != fingerprint(path)
        ):
            raise ValueError("Checkout changed since last publication")
    else:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.exists() or path.is_symlink():
            raise ValueError("Checkout already exists")
        git(
            directory,
            "-c",
            "core.hooksPath=/dev/null",
            "worktree",
            "add",
            "--detach",
            "--no-checkout",
            str(path),
            head,
        )
        try:
            git(path, "-c", "core.hooksPath=/dev/null", "read-tree", head)
            populate(root / "snapshot", path, case)
            missing = [
                n
                for n in git(path, "ls-files", "-z").split(b"\0")
                if n and not (path / os.fsdecode(n)).is_file()
            ]
            if missing:
                subprocess.run(
                    [
                        "git",
                        "-c",
                        "core.hooksPath=/dev/null",
                        "update-index",
                        "--skip-worktree",
                        "-z",
                        "--stdin",
                    ],
                    input=b"\0".join(missing) + b"\0",
                    cwd=path,
                    check=True,
                    timeout=30,
                    env={
                        k: v for k, v in os.environ.items() if not k.startswith("GIT_")
                    },
                )
        except Exception:
            git(
                directory,
                "-c",
                "core.hooksPath=/dev/null",
                "worktree",
                "remove",
                "--force",
                str(path),
            )
            raise
    for name, body in candidate.items():
        put(path, name, body)
    tmp = marker.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(dict(path=str(path), digest=fingerprint(path), commit=head))
    )
    tmp.replace(marker)


def validate_options(case):
    kind = case.setdefault("isolation", "snapshot")
    build = case.setdefault("build_target", "")
    shared = case.setdefault("share_project", False)
    if (
        kind not in ("snapshot", "project")
        or not isinstance(shared, bool)
        or not isinstance(build, str)
    ):
        raise ValueError("Invalid workspace options")
    if (build or shared) and kind != "project":
        raise ValueError("Project sharing and build targets require project isolation")
    if build and (
        not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}", build)
        or case.get("mode") == "inspect"
    ):
        raise ValueError("Use one simple Makefile target on a writable job")
