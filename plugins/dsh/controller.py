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
from recovery import rounds
import teams
import pool_bridge
from assignments import validate_members
from executor import BUDGET
from projects import JOBS as LAB, resolve_job as resolve, prepare, freeze

APP = Path(__file__).resolve().with_name("job.py")
_config = Path.home() / ".config/codex-dsh/worker-python"
PYTHON = _config.read_text().strip() if _config.is_file() else sys.executable

WAIT = 2460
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
    mode: Literal["auto", "inspect", "edit", "repair", "patch"] = "auto",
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
    examples: list[list] | None = None,
    skip_verification: bool = False,
) -> str:
    """Default auto verifies. Use create for new files, inspect with files. test=existing relative path. Supply independent examples=[[file,func,args,expected]] or C/C++/Java/Bash main stdin cases. Frozen test may be a Bash harness or a local .schema.json for one JSON file. Text can generate short commands. Wait by default."""
    if skip_verification and mode != "patch":
        raise ValueError("Explicit skip requires patch mode")
    if mode == "patch" and not skip_verification:
        mode = "edit"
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
        examples,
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
    examples=None,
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
    if mode == "inspect" and not files and context:
        files, context = context, None
    if test and (
        not test.endswith(
            (
                ".py",
                ".mjs",
                ".cjs",
                ".js",
                ".c",
                ".cpp",
                ".cc",
                ".cxx",
                ".java",
                ".sh",
                ".json",
            )
        )
        or test.startswith(
            (
                "-",
                "/",
                "gcc ",
                "cc ",
                "javac ",
                "java ",
                "pytest ",
                "python ",
                "python3 ",
                "node ",
                "bash ",
                "sh ",
                "make ",
            )
        )
        or any(x in test for x in (";", "|", "&", "\n"))
    ):
        raise ValueError("Expected a test source path")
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
        or examples is not None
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
                examples=examples,
            )
        )
        req["case"] = case
    elif base != "WORKTREE":
        raise ValueError("Select files to use a Git revision")
    return req, contents


AUTO_REVIEW = "Read all changed files. Check the task requirements, compatibility and edge cases. Flag concrete defects only."


def add_review(req):
    case = req.get("case", {})
    if (
        not case.get("automatic")
        or case.get("mode") != "edit"
        or case.get("test")
        or case.get("build_target")
        or BUDGET
        or case.get("blind_review")
        or teams.select_backend() != "acp"
    ):
        return
    members = case.get("members") or [
        dict(
            task="Implement the full goal in the assigned files.",
            files=case["files"],
            create=case["create"],
            stage=1,
        )
    ]
    if len(members) >= 4 or any(
        m["stage"] != 1 or not (m.get("files") or m.get("create")) for m in members
    ):
        return
    case["members"] = validate_members([*members, dict(task=AUTO_REVIEW, stage=2)])[0]
    case["blind_review"] = True
    case["auto_review"] = True
    if "continuity" in req:
        req["continuity"]["names"].append(None)


def launch(req, contents):
    add_review(req)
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
    examples: list[list] | None = None,
) -> str:
    """One blocking goal with 2–4 {task,files?,create?,name?,after?,model?} members. Combine investigation, edits and tests. Disjoint writes. Use review for blind review. Project isolation supports Make/CMake."""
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
    if not writes and (
        test or support or select or build_target or examples is not None
    ):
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
        examples,
    )
    if writes:
        req["case"].update(members=members, blind_review=bool(review))
        add_review(req)
        members = req["case"]["members"]
        if req["case"].get("auto_review"):
            review = AUTO_REVIEW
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
    if not writes:
        req["members"] = members
    launched = launch(req, contents)
    if wait_seconds > 0:
        return await dsh_result(launched["id"], wait_seconds)
    return json.dumps(launched)


async def dsh_batch(items: list[dict], wait_seconds: int = WAIT) -> str:
    """Run 1–4 independent submissions. Wait and return results together."""
    if not 1 <= len(items) <= 4:
        raise ValueError("Expected one to four tasks")
    requests = []
    for raw in items:
        item = dict(raw)
        skip = item.pop("skip_verification", False)
        if type(skip) is not bool or (skip and item.get("mode") != "patch"):
            raise ValueError("Explicit skip requires patch mode")
        if item.get("mode") == "patch" and not skip:
            item["mode"] = "edit"
        requests.append(prepare_request(**item))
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
    """Collect one job or up to eight IDs. No model call."""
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
                status="running" if age < dashboard.STALL_SECONDS else "stalled",
                seconds=int(age),
                hint="Continue with dsh_result using this ID. Do not resubmit.",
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
                    for k in ("id", "answer", "status", "metrics", "handoff")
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
    source: Literal["patch", "test", "failure", "review"],
    match: str = "",
    offset: int = 0,
) -> str:
    """Review a lossless candidate page or filter patch, test or failure lines."""
    root = resolve(job)
    if not (root / "summary.json").exists() or (root / "pending").exists():
        raise ValueError("No completed repair")
    dashboard.event(root, "evidence")
    return query(job, "--show", source, "--match=" + match, "--offset", str(offset))


async def dsh_followup(job: str, task: str, wait_seconds: int = WAIT) -> str:
    """Revise the same job. Three rounds total."""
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
            and 0 < rounds(rows) < 3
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
    """Cancel a running job."""
    root = resolve(job)
    if not (root / "pending").exists():
        return json.dumps(dict(id=job, status="not running"))
    (root / "cancel").touch()
    dashboard.event(root, "cancel")
    return json.dumps(dict(id=job, status="cancellation requested"))


def dsh_dashboard() -> str:
    """Refresh local dashboard and return path."""
    return json.dumps(dashboard.publish(LAB, refresh=True), separators=(",", ":"))
