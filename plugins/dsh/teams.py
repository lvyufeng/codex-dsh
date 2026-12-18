"""Explicit, workspace-scoped ACP session continuity across separate jobs."""

import fcntl
import hashlib
import json
from contextlib import contextmanager
from pathlib import Path
import re
import shutil
import time

from executor import select_backend


class TeamError(Exception):
    pass


def key(team, workspace, model, members, context, review):
    path = Path(workspace)
    if (
        not isinstance(team, str)
        or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", team)
        or not path.is_absolute()
        or not path.is_dir()
    ):
        raise ValueError("Use a team name and an absolute existing workspace")
    roles = {}
    for m in members[:-1] if review else members:
        if "name" not in m:
            raise ValueError("Team members require stable names")
        roles[m["name"]] = [
            sorted(m["files"]),
            sorted(m["create"]),
            m["stage"],
            sorted(m.get("after", [])),
            *([m["model"]] if "model" in m and m["model"] != model else []),
        ]
    scope = [
        str(path.resolve()),
        team,
        model,
        roles,
        sorted(context or []),
        bool(review),
    ]
    return hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()


def clear_work(work):
    work.mkdir(exist_ok=True)
    for path in work.iterdir():
        if not path.is_symlink() and path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()


@contextmanager
def active(root):
    """Serialize a team across MCP processes. Publish IDs only after acceptance checks."""
    config = root / "continuity.json"
    if not config.exists():
        yield
        return
    if select_backend() != "acp":
        raise TeamError("Persistent teams require ACP")
    opts = json.loads(config.read_text())
    home = root.parent.parent / "teams" / opts["key"]
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (home / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise TeamError("Team busy. Wait for its current job.") from None
        state = home / "sessions.json"
        saved = json.loads(state.read_text()) if state.exists() else {}
        follow = (root / "attempts.json").exists()
        if follow and saved.get("job") != root.name:
            raise TeamError("Team advanced. Continue its most recent job.")
        if not follow and (
            opts.get("reset") or time.time() - saved.get("at", 0) > 7 * 86400
        ):
            saved = {}
        state.unlink(missing_ok=True)
        slots = {}
        try:
            for index, name in enumerate(opts["names"], 1):
                if not name:  # Never carry blind reviewers across jobs.
                    continue
                child = root / "team" / str(index)
                child.mkdir(parents=True, exist_ok=True)
                work = home / (name if name != "lock" else ".member-lock")
                clear_work(work)
                link = child / "work"
                link.unlink(missing_ok=True)
                link.symlink_to(work, target_is_directory=True)
                slots[name] = (child, work)
                session = saved.get("sessions", {}).get(name)
                if session and not follow:
                    (child / "resume.json").write_text(json.dumps(session))
            yield
            final = root / (
                "summary.json" if (root / "task.json").exists() else "answer.json"
            )
            if (
                (root / "cancel").exists()
                or not final.exists()
                or json.loads(final.read_text())["status"]
                not in {"completed", "review", "unverified"}
            ):
                return
            sessions = {}
            for name, (child, _) in slots.items():
                last = json.loads((child / "attempts.json").read_text())[-1]
                if (
                    last.get("backend") != "acp"
                    or not last.get("session")
                    or last["code"]
                ):
                    return
                if not last.get("model_switched"):
                    sessions[name] = last["session"]
            tmp = state.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(dict(at=time.time(), job=root.name, sessions=sessions))
            )
            tmp.replace(state)
        finally:
            for child, work in slots.values():
                (child / "work").unlink(missing_ok=True)
                clear_work(work)
