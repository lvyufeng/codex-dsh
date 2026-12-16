"""Shared job interface for Codex MCP and CLI sessions."""

from pathlib import Path
from typing import Literal
import json
import subprocess
import sys
import tempfile
import time
import asyncio
import threading
import shutil


import dashboard
import teams
import pool_bridge
from assignments import validate_members
from executor import BUDGET
from projects import JOBS as LAB, resolve_job as resolve, prepare, freeze

APP = Path(__file__).resolve().with_name("job.py")
_config = Path.home() / ".config/codex-dsh/worker-python"
PYTHON = _config.read_text().strip() if _config.is_file() else sys.executable

WAIT = 1080
Model = Literal["deepseek-v4.1-flash", "minimax-m4"]


def start(root, body):
    if not shutil.which("dsh"):
        raise RuntimeError("Local DSH CLI missing from PATH")
    lock = root / "pending"
    with lock.open("x") as f:
        f.write(str(time.time()))
    try:
        if not (root / "view.json").exists() and not (root / "attempts.json").exists():
            case = body.get("case", {})
            members = case.get("members", body.get("members", []))
            (root / "view.json").write_text(
                json.dumps(
                    dict(
                        model=body.get("model"),
                        mode=case.get("mode", "text"),
                        project=Path(case.get("workspace", "")).name,
                        projectMode=bool(case.get("project")),
                        members=[
                            {
                                "name": m.get("name"),
                                "model": m.get("model", body["model"]),
                            }
                            for m in members
                        ],
                    )
                )
            )
        dashboard.event(
            root, "followup" if (root / "attempts.json").exists() else "submit"
        )
        with (root / "request.json").open("w") as f:
            json.dump(body, f)
        size = (
            4
            if body.get("revise") or (root / "text-state.json").exists()
            else len(
                body.get("members") or body.get("case", {}).get("members") or [None]
            )
        )
        with pool_bridge.attach(size) as opts:
            child = subprocess.Popen(
                [PYTHON, "-B", str(APP), root.name],
                cwd=LAB,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                **opts,
            )

        threading.Thread(target=child.wait, daemon=True).start()
    except Exception:
        (root / "request.json").unlink(missing_ok=True)
        lock.unlink(missing_ok=True)
        raise
    return {"id": root.name, "status": "running"}


async def dsh_submit(
    task: str,
    model: Model = "deepseek-v4.1-flash",
    workspace: str = "",
    mode: Literal["auto", "inspect", "edit", "repair"] = "auto",
    base: str = "WORKTREE",
    files: list[str] | None = None,
    create: list[str] | None = None,
    context: list[str] | None = None,
    test: str = "",
    select: str = "",
    support: list[str] | None = None,
    wait_seconds: int = WAIT,
    isolation: Literal["snapshot", "project"] = "snapshot",
    share_project: bool = False,
    build_target: str = "",
) -> str:
    """Delegate text or selected files. File tasks require an absolute workspace. Snapshot local files or a Git ref. Inspect reads only. Edit produces an unverified patch. Repair requires a failing pytest or Node test. Waits for completion by default. Use 0 for background. Project isolation includes tracked code for local verification and a detached checkout on successful edits. Only set share_project with permission for full source. build_target runs sandboxed make."""
    request = prepare_request(
        task,
        model,
        workspace,
        mode,
        base,
        files,
        create,
        context,
        test,
        select,
        support,
        isolation,
        share_project,
        build_target,
    )
    launched = launch(*request)
    if wait_seconds > 0:
        return await dsh_result(launched["id"], wait_seconds)
    return json.dumps(launched)


def prepare_request(
    task,
    model="deepseek-v4.1-flash",
    workspace="",
    mode="auto",
    base="WORKTREE",
    files=None,
    create=None,
    context=None,
    test="",
    select="",
    support=None,
    isolation="snapshot",
    share_project=False,
    build_target="",
):
    contents = {}
    if not all(
        isinstance(value, str) for value in (task, workspace, mode, base, test, select)
    ) or not all(
        value is None
        or isinstance(value, list)
        and all(isinstance(path, str) for path in value)
        for value in (files, create, context, support)
    ):
        raise ValueError("Invalid task fields")
    if model not in ("deepseek-v4.1-flash", "minimax-m4"):
        raise ValueError("Unsupported model")
    if not task.strip() or len(task) > 6000:
        raise ValueError("Provide a task of 1 to 6000 characters")
    req = dict(model=model, task=task)
    if (
        not isinstance(share_project, bool)
        or not isinstance(build_target, str)
        or isolation not in ("project", "snapshot")
    ):
        raise ValueError("Invalid project options")
    if (
        files
        or create
        or context
        or test
        or support
        or select
        or mode != "auto"
        or isolation == "project"
        or share_project
        or build_target
    ):
        case, contents = prepare(
            dict(
                workspace=workspace,
                mode=mode,
                base=base,
                issue=task,
                files=files or [],
                create=create or [],
                context=context or [],
                test=test,
                select=select,
                support=support or [],
                isolation=isolation,
                share_project=share_project,
                build_target=build_target,
            )
        )
        req["case"] = case
    elif base != "WORKTREE":
        raise ValueError("Select files to use a Git revision")
    return req, contents


def launch(req, contents):
    LAB.mkdir(mode=0o700, parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="run-", dir=LAB))
    try:
        if "case" in req:
            freeze(root, req["case"], contents)
        if "continuity" in req:
            (root / "continuity.json").write_text(json.dumps(req.pop("continuity")))
        launched = start(root, req)
    except Exception:
        shutil.rmtree(root)
        raise
    return launched


async def dsh_swarm(
    task: str,
    members: list[dict],
    review: str = "",
    workspace: str = "",
    context: list[str] | None = None,
    test: str = "",
    select: str = "",
    support: list[str] | None = None,
    base: str = "WORKTREE",
    model: Model = "deepseek-v4.1-flash",
    wait_seconds: int = WAIT,
    team: str = "",
    reset_team: bool = False,
    isolation: Literal["snapshot", "project"] = "snapshot",
    share_project: bool = False,
    build_target: str = "",
    review_model: Model | None = None,
) -> str:
    """One goal, 2-4 members {task, files?, create?, name?, after?:[names], stage?, model?}. Named peers may ask questions and negotiate implementation details. Stage 2 waits for stage 1. Optional review adds a blind reviewer for 1-3 writers. Set review_model for a different reviewer. All DSH roles use Max. Set team and absolute workspace to reuse named ACP sessions across jobs. reset_team starts fresh. Project isolation checks tracked source locally. share_project requires authorization for full source. build_target runs sandboxed make."""
    if not isinstance(team, str) or not isinstance(reset_team, bool):
        raise ValueError("Expected a team name and boolean reset_team")
    if reset_team and not team:
        raise ValueError("reset_team requires team")
    if BUDGET:
        raise ValueError(
            "Swarm requires unmetered DSH. Use individual submissions for a DSH budget."
        )
    if not isinstance(review, str) or not isinstance(members, list):
        raise ValueError("Expected member list and review criteria string")
    if review_model is not None and not review:
        raise ValueError("review_model requires review criteria")
    if review:
        members = [
            *members,
            dict(
                task=review,
                stage=2,
                model=model if review_model is None else review_model,
            ),
        ]
    members, files, create = validate_members(members)
    if review and any(
        m["stage"] != 1 or not (m["files"] or m["create"]) for m in members[:-1]
    ):
        raise ValueError("Review expects 1-3 parallel writers")
    writes = bool(files or create)
    if not writes and (test or support or select or build_target):
        raise ValueError("Verification requires editable files")
    req, contents = prepare_request(
        task,
        model,
        workspace,
        "inspect" if context and not writes else "auto",
        base,
        files if writes else context,
        create,
        context if writes else None,
        test,
        select,
        support,
        isolation,
        share_project,
        build_target,
    )
    if team:
        if teams.select_backend() != "acp":
            raise ValueError("Named teams require ACP")
        scope = teams.key(
            team,
            workspace,
            model,
            members,
            req.get("case", {}).get("context", context),
            review,
        )
        req["continuity"] = dict(
            key=scope, names=[m.get("name") for m in members], reset=reset_team
        )
    if writes:
        req["case"].update(members=members, blind_review=bool(review))
    else:
        req["members"] = members
    launched = launch(req, contents)
    if wait_seconds > 0:
        return await dsh_result(launched["id"], wait_seconds)
    return json.dumps(launched)


async def dsh_batch(items: list[dict], wait_seconds: int = WAIT) -> str:
    """Run 1-4 independent dsh_submit requests concurrently. Return ordered results together. One shared wait_seconds, zero for background."""
    if not 1 <= len(items) <= 4:
        raise ValueError("Expected one to four tasks")
    requests = [prepare_request(**item) for item in items]
    jobs = []
    for req, contents in requests:
        try:
            jobs.append(launch(req, contents))
        except (OSError, RuntimeError) as exc:
            jobs.append(dict(status="failed", error=type(exc).__name__))
    if wait_seconds <= 0:
        return json.dumps(jobs, separators=(",", ":"))

    async def collect(job):
        if "id" not in job:
            return job
        try:
            return json.loads(await dsh_result(job["id"], wait_seconds))
        except (OSError, ValueError, subprocess.SubprocessError):
            return dict(id=job["id"], status="result unavailable")

    results = await asyncio.gather(*(collect(job) for job in jobs))
    return json.dumps(results, ensure_ascii=False, separators=(",", ":"))


async def dsh_result(job: str | list[str], wait_seconds: int = WAIT) -> str:
    """Read compact status, counts, usage and worker claim. Pass one ID or up to eight IDs for one shared wait. Never starts a model."""
    if isinstance(job, list):
        if not 1 <= len(job) <= 8 or len(set(job)) != len(job):
            raise ValueError("Provide one to eight distinct IDs")
        results = await asyncio.gather(
            *(dsh_result(item, wait_seconds) for item in job)
        )
        return "[" + ",".join(results) + "]"
    root = resolve(job)
    deadline = time.monotonic() + max(0, min(wait_seconds, WAIT))
    while True:
        try:
            age = time.time() - (root / "pending").stat().st_mtime
        except FileNotFoundError:
            break
        if time.monotonic() >= deadline:
            packet = dict(
                id=job,
                status="running" if age < WAIT + 60 else "stalled",
                seconds=int(age),
            )
            try:
                packet["steps"] = json.loads((root / "progress.json").read_text())[
                    "steps"
                ]
            except FileNotFoundError:
                pass
            return json.dumps(packet)
        await asyncio.sleep(0.5)
    for name in ("error.json", "answer.json"):
        if (root / name).exists():
            data = json.loads((root / name).read_text())
            if data.get("status") == "completed":
                data = {
                    k: data[k]
                    for k in ("id", "answer", "status", "metrics")
                    if data.get(k) or k == "answer"
                }
            else:
                for k in ("tokens", "partial", "backend", "model"):
                    data.pop(k, None)
            return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if not (root / "summary.json").exists():
        return json.dumps(dict(id=job, status="incomplete"))
    return await asyncio.to_thread(query, job)


def query(*args):
    return subprocess.check_output(
        [PYTHON, "-B", str(APP.with_name("brief.py")), *args],
        cwd=LAB,
        text=True,
        timeout=10,
    ).strip()


def dsh_evidence(
    job: str,
    source: Literal["patch", "test", "failure"],
    match: str = "",
    offset: int = 0,
) -> str:
    """Read one bounded patch, test or diagnostic excerpt. Match a literal or continue from next."""
    root = resolve(job)
    if not (root / "summary.json").exists() or (root / "pending").exists():
        raise ValueError("No completed repair")
    dashboard.event(root, "evidence")
    return query(job, "--show", source, "--match=" + match, "--offset", str(offset))


async def dsh_followup(job: str, task: str, wait_seconds: int = WAIT) -> str:
    """Continue a finished task in the same DSH session and scope. Three total turns including retries. Metered."""
    root = resolve(job)
    if not 0 < len(task.strip()) <= 3000 or any(
        (root / f).exists() for f in ("cancel", "error.json", "pending")
    ):
        raise ValueError("Invalid feedback or unavailable session")
    patch = (root / "summary.json").exists()
    if patch:
        summary = json.loads((root / "summary.json").read_text())
        rows = json.loads((root / "attempts.json").read_text())
        ok = (
            summary["status"] in {"unverified", "review"}
            and (not BUDGET or summary["usage_complete"])
            and 0 < len(rows) < 3
            and (not BUDGET or summary["tokens"] < BUDGET)
            and (rows[-1].get("session") or rows[-1].get("swarm"))
        )
        model = rows[-1]["model"] if rows else None
    else:
        state = json.loads((root / "text-state.json").read_text())
        ok = (
            state["turn"] < 3
            and (state.get("session") or state.get("members"))
            and state["ok"]
            and (not BUDGET or not state.get("partial"))
            and (not BUDGET or state["tokens"] < BUDGET)
        )
        model = state["model"]
    if not ok:
        raise ValueError("Session or budget exhausted")
    launched = start(root, dict(task=task, model=model, revise=patch))
    if wait_seconds > 0:
        return await dsh_result(job, wait_seconds)
    return json.dumps(launched)


def dsh_cancel(job: str) -> str:
    """Request cancellation of an active job, then check dsh_result for its outcome."""
    root = resolve(job)
    if not (root / "pending").exists():
        return json.dumps(dict(id=job, status="not running"))
    (root / "cancel").touch()
    dashboard.event(root, "cancel")
    return json.dumps(dict(id=job, status="cancellation requested"))


def dsh_dashboard() -> str:
    """Refresh the local offline dashboard and return its path and counts. No inference."""
    return json.dumps(dashboard.publish(LAB), separators=(",", ":"))
