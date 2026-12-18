"""Local, read-only HTML operations view. Only allowlisted metadata leaves job storage."""

from contextlib import suppress
import asyncio
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
import sqlite3
import astra_usage
from recovery import rounds
import time

from projects import JOBS

# The pending timestamp is refreshed at each new member turn.
STALL_SECONDS = 600 + 1800 + 180

OUTCOMES = {
    "running",
    "stalled",
    "completed",
    "review",
    "unverified",
    "escalate",
    "blocked",
    "cancelled",
    "failed",
    "incomplete",
}
MODELS = {"deepseek-v4.1-flash": "Flash", "minimax-m4": "M4"}
KINDS = {"text", "edit", "repair", "inspect"}
ACTIONS = {
    "start",
    "submit",
    "followup",
    "evidence",
    "cancel",
    "baseline",
    "worker",
    "verify",
    "publish",
    "finish",
    "schedule",
    "reply",
}


def read(path, default=None):
    try:
        return json.loads(path.read_text()) if not path.is_symlink() else default
    except (OSError, ValueError):
        return default


def label(value, default=""):
    return (
        value
        if isinstance(value, str) and re.fullmatch(r"[\w.-]{1,56}", value)
        else default
    )


def events(root):
    file = root / "events.jsonl"
    if not file.is_file():
        return []
    data = []
    with file.open() as stream:
        for line in stream:
            with suppress(ValueError, TypeError, KeyError):
                item = json.loads(line)
                if item["action"] in ACTIONS:
                    data.append((item["action"], int(item["at"])))
    return data


def describe(root):
    trace = events(root)
    actions = [a for a, _ in trace]
    header = read(root / "view.json", {})
    task = read(root / "task.json", {}) or read(root / "inspect.json", {})
    state = read(root / "text-state.json", {})
    report = (
        read(root / "error.json", {})
        or read(root / "answer.json", {})
        or read(root / "summary.json", {})
    )
    history = read(root / "attempts.json", [])
    last = history[-1] if history else {}
    live = read(root / "schedule.json", {})
    pending = root / "pending"
    status = report.get("status", "incomplete")
    if pending.exists():
        status = (
            "running"
            if time.time() - pending.stat().st_mtime < STALL_SECONDS
            else "stalled"
        )
    specs = task.get("members") or state.get("members") or header.get("members") or []
    deps = (
        (live.get("edges") if status == "running" else last.get("dependencies"))
        or live.get("edges")
        or last.get("dependencies")
        or {}
    )
    model = header.get("model") or report.get("model") or last.get("model")
    members = []
    workers = []
    for i, m in enumerate(specs, 1):
        slot = root / "team" / str(i)
        calls = read(slot / "attempts.json", [])
        workers.extend(calls)
        name = label(
            m.get("name"),
            "review" if task.get("blind_review") and i == len(specs) else f"worker-{i}",
        )
        active = live.get("active", [])
        phase = "waiting"
        if calls:
            phase = "done" if not calls[-1].get("code") else "error"
        if status == "running":
            if i in active:
                phase = "active"
            elif live and i not in live.get("done", []):
                phase = "waiting"
        parents = deps.get(str(i), [])
        members.append(
            dict(
                name=name,
                model=MODELS.get(
                    (calls[-1].get("model") if calls else None)
                    or m.get("model")
                    or model,
                    "—",
                ),
                phase=phase,
                parents=[p for p in parents if type(p) is int and 1 <= p <= len(specs)],
                turns=len(calls),
                tools=sum(a.get("tools", 0) for a in calls),
                resumed=sum(bool(a.get("resumed")) for a in calls),
            )
        )
    if not specs:
        workers = history

    def count(key):
        return sum(a.get("metrics", {}).get(key, 0) for a in history)

    confirmed = sum(a.get("effort") == "max" for a in workers)
    configured = sum(a.get("requested_effort") == "max" for a in workers)
    effort = (
        "max"
        if workers and confirmed == len(workers)
        else "configured"
        if configured and not confirmed
        else "partial"
        if confirmed
        else "unknown"
    )
    mode = task.get("mode", report.get("mode", header.get("mode", "text")))
    observed = "submit" in actions
    followups = actions.count("followup") if observed else None
    routes = {m["model"] for m in members if m["model"] != "—"}
    metrics = dict(
        resumed=count("resumed"),
        pool_hits=sum(bool(a.get("pool_hit")) for a in workers)
        if any("pool_hit" in a for a in workers)
        else count("pool_hits"),
        exchanges=count("exchanges"),
    )
    limit = max((row.get("output_limit", 0) for row in workers), default=0)
    return dict(
        outputLimit=limit,
        continued=sum(bool(row.get("continued")) for row in workers),
        truncated=sum(row.get("reason") == "max-tokens" for row in workers),
        id=root.name,
        project=label(
            Path(task.get("workspace", "")).name or header.get("project"), "—"
        ),
        updated=trace[-1][1] if trace else int(root.stat().st_mtime),
        created=trace[0][1] if observed else None,
        model="Flash + M4"
        if len(routes) > 1
        else next(iter(routes), MODELS.get(model, "—")),
        effort=effort,
        confirmed=confirmed,
        turns=len(workers),
        mode=mode if mode in KINDS else "text",
        status=status if status in OUTCOMES else "incomplete",
        members=members,
        projectMode=bool(task.get("project") or header.get("projectMode")),
        checkout=(root / "checkout.json").is_file(),
        review=last.get("review") == "PASS",
        verification=label(report.get("verification_kind")),
        original_tests=last.get("regression", {}).get("passed"),
        self_tests=last.get("self_tests", {}).get("passed"),
        compile=last.get("compile") if type(last.get("compile")) is int else None,
        documentation=bool(task.get("files") or task.get("create"))
        and all(
            path.lower().endswith(
                (".md", ".mdx", ".rst", ".tex", ".bib", ".typ", ".adoc")
            )
            for path in task.get("files", []) + task.get("create", [])
        ),
        rounds=rounds(history),
        retries=max(0, rounds(history) - 1 - followups) if observed else None,
        followups=followups,
        evidence=actions.count("evidence") if observed else None,
        cancel=actions.count("cancel") if observed else None,
        trace=trace[-16:],
        seconds=round(sum(a.get("seconds", 0) for a in history), 1),
        passed=report.get("passed"),
        expected=report.get("expected"),
        build=last.get("test", {}).get("build"),
        **metrics,
    )


def collect(jobs=JOBS):
    result = []
    candidates = []
    for root in jobs.glob("run-*"):
        if not re.fullmatch(r"run-[a-z0-9_-]{8}", root.name) or root.is_symlink():
            continue
        with suppress(OSError):
            log = root / "events.jsonl"
            candidates.append(((log if log.exists() else root).stat().st_mtime, root))
    for _, root in sorted(candidates, reverse=True)[:100]:
        with suppress(
            OSError, ValueError, TypeError, KeyError, AttributeError, IndexError
        ):
            result.append(describe(root))
    return result


def render(rows, usage=None):
    data = json.dumps(
        dict(at=int(time.time()), rows=rows, usage=usage),
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    return (
        Path(__file__)
        .with_name("dashboard.html")
        .read_text()
        .replace(
            "__BOARD_DATA__",
            data.replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026"),
        )
    )


def metering(jobs, refresh, rows):
    # Only the device owner can opt the local dashboard into rollout accounting.
    marker = Path.home() / ".config/codex-dsh/astra-metrics"
    if jobs != JOBS or not marker.is_file():
        return None
    saved = jobs.parent / "astra-hour.json"
    cached = read(saved, {})
    if (
        not refresh
        and isinstance(cached, dict)
        and "after_text_tokens" in cached
        and time.time() - cached.get("at", 0) < 60
    ):
        return cached
    try:
        observer = marker.read_text().strip()
        summary = astra_usage.snapshot(
            Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")),
            submitted={row["id"]: row["created"] for row in rows if row["created"]},
            job_modes={row["id"]: row.get("mode") for row in rows},
            observer=observer if re.fullmatch("[0-9a-f]{64}", observer) else "",
        )
        if summary:
            recent = [
                r
                for r in rows
                if r["created"] and summary["at"] - 3600 <= r["created"] < summary["at"]
            ]
            summary["outcomes"] = {
                s: sum(r["status"] == s for r in recent)
                for s in (
                    "review",
                    "completed",
                    "unverified",
                    "escalate",
                    "blocked",
                    "failed",
                    "running",
                )
            }
            patches = [
                r
                for r in recent
                if r["mode"] in ("edit", "repair")
                and r["status"] in ("review", "unverified")
            ]
            code = [r for r in patches if not r["documentation"]]
            summary["outcomes"].update(
                code=len(code),
                compiled=sum(r["compile"] == 0 for r in code),
                documents=len(patches) - len(code),
                independently_checked=sum(r["status"] == "review" for r in code),
                self_checked=sum(bool(r["self_tests"]) for r in code),
            )
            summary["outcomes"]["truncated"] = sum(r["truncated"] for r in recent)
            summary["outcomes"]["continued"] = sum(r["continued"] for r in recent)
            with tempfile.NamedTemporaryFile(
                dir=jobs.parent, mode="w", delete=False
            ) as f:
                json.dump(summary, f)
            os.replace(f.name, saved)
        return summary
    except (OSError, sqlite3.Error, ValueError):
        return None


async def maintain():
    """Refresh an opted-in dashboard even when no new DSH jobs arrive."""
    marker = Path.home() / ".config/codex-dsh/astra-metrics"
    while True:
        await asyncio.sleep(60)
        if marker.is_file():
            with suppress(OSError, ValueError, TypeError):
                await asyncio.to_thread(publish, periodic=True)


def publish(jobs=JOBS, refresh=False, periodic=False):
    jobs.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = jobs.parent / "dashboard.html"
    with (jobs.parent / ".dashboard.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if periodic and dest.exists() and time.time() - dest.stat().st_mtime < 55:
            return
        rows = collect(jobs)
        usage = metering(jobs, refresh, rows)
        body = render(rows, usage)
        with tempfile.NamedTemporaryFile(
            dir=jobs.parent, mode="w", encoding="utf-8", delete=False
        ) as out:
            out.write(body)
        os.replace(out.name, dest)
    return dict(
        path=str(dest),
        **(
            {
                "astra": {
                    k: usage[k]
                    for k in (
                        "requests",
                        "uncached",
                        "output",
                        "dispatches",
                        "lookups",
                        "partial",
                    )
                }
            }
            if refresh and usage
            else {}
        ),
        jobs=len(rows),
        running=sum(r["status"] == "running" for r in rows),
    )


def event(root, action):
    # An unavailable local report must never abort an otherwise useful job.
    with suppress(OSError, ValueError, TypeError):
        with (root / "events.jsonl").open("a") as stream:
            stream.write(json.dumps(dict(at=int(time.time()), action=action)) + "\n")
        if action not in {"submit", "worker"}:
            publish(root.parent)


def schedule(root, edges, done, running):
    if not (root / "view.json").exists():
        return
    with suppress(OSError):
        tmp = root / "schedule.tmp"
        tmp.write_text(
            json.dumps(
                dict(
                    edges={i: sorted(v) for i, v in edges.items()},
                    done=list(done),
                    active=[peer or i for i, peer in running.values()],
                )
            )
        )
        tmp.replace(root / "schedule.json")
        event(root, "schedule")
