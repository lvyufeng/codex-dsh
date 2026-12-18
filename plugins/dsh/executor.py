"""Backend dispatch for one bounded DSH turn. Never replay uncertain work."""

import collections
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import subprocess
import time

from brief import clean
from acp_worker import dispatch_acp

ADAPTER = Path(__file__).resolve().with_name("backend.mjs")
BUDGET = int(os.environ.get("CODEX_DSH_TOKEN_BUDGET", "0"))
if BUDGET < 0:
    raise ValueError("Expected a nonnegative token budget")
TIMEOUT = 1800
IDLE_TIMEOUT = 600
QUEUE_TIMEOUT = 600


def select_backend():
    mode = os.environ.get("CODEX_DSH_BACKEND", "auto")
    if mode == "acp" and BUDGET:
        raise ValueError(
            "ACP does not report billed usage. Use headless for a token budget."
        )
    if mode == "acp" or (
        mode == "auto"
        and not BUDGET
        and (Path.home() / ".dsh/profiles/acp/cordis.yml").is_file()
    ):
        return "acp"
    if mode not in {"auto", "direct", "headless"}:
        raise ValueError("Unknown backend")
    if mode != "direct" and shutil.which("node") and ADAPTER.exists():
        try:
            if (
                subprocess.check_output(
                    ["node", str(ADAPTER), "--check"],
                    timeout=8,
                    stderr=subprocess.DEVNULL,
                ).strip()
                == b"0.2.7"
            ):
                return "headless"
        except (OSError, subprocess.SubprocessError):
            pass
    if mode == "headless":
        raise RuntimeError("Headless backend unavailable")
    return "direct"


def direct(root, req):
    """Compatibility path for a machine without the pinned Node backend."""
    start = time.monotonic()
    active = start
    cmd = [
        req["cli"],
        "--profile",
        "headless",
        "--patch",
        req["patch"],
        "--json",
        "--permission-mode",
        "read-only" if req["textOnly"] else "workspace-write",
        "--approval-policy",
        "never",
    ]
    if req["session"]:
        cmd.extend(["--session-id", req["session"]])
    usage = collections.Counter()
    row = dict(
        model=req["model"],
        backend="direct",
        steps=0,
        missing=0,
        usage=usage,
        reason="incomplete",
    )
    with (
        subprocess.Popen(
            [*cmd, "-"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=root / "work",
            start_new_session=True,
        ) as proc,
        selectors.DefaultSelector() as sel,
    ):
        sel.register(proc.stdout, selectors.EVENT_READ)
        buf = b""
        stopped = None
        try:
            proc.stdin.write(req["task"].encode())
            proc.stdin.close()
            while True:
                if (root / "cancel").exists():
                    stopped = "cancelled"
                elif (
                    time.monotonic() - start >= req["timeout"]
                    or time.monotonic() - active >= req["idle_timeout"]
                ):
                    stopped = "timeout"
                if stopped:
                    break
                if not sel.select(0.2):
                    continue
                part = os.read(proc.stdout.fileno(), 65536)
                lines = (buf + part).split(b"\n")
                buf = lines.pop() if part else b""
                for line in lines:
                    if not line:
                        continue
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if e.get("phase") == "step_end":
                        active = time.monotonic()
                        row["steps"] += 1
                        sample = e.get("usage") or {}
                        row["missing"] += int(not sample.get("totalTokens"))
                        usage.update(sample)
                        if req["limit"] and usage["totalTokens"] >= req["limit"]:
                            stopped = "budget"
                    if e.get("type") == "final":
                        row.update(
                            reason=(e.get("reason") or {}).get("kind"),
                            session=e.get("sessionId"),
                            summary=e.get("text", "")[:400],
                        )
                if not part:
                    try:
                        proc.wait(
                            timeout=max(
                                0.1, req["timeout"] - (time.monotonic() - start)
                            )
                        )
                    except subprocess.TimeoutExpired:
                        stopped = "timeout"
                    break
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
        row.update(code=proc.returncode, seconds=round(time.monotonic() - start, 2))
        if stopped:
            row.update(reason=stopped, code=124 if stopped == "timeout" else 1)
        if row["code"] == 0 and (
            not row.get("session")
            or req["session"]
            and row["session"] != req["session"]
        ):
            row.update(reason="session-mismatch", code=1)
    return row


def dispatch(root, model, prompt, session, patch):
    cli = shutil.which("dsh")
    if not cli:
        raise FileNotFoundError("Local DSH required")
    previous = root / "attempts.json"
    history = json.loads(previous.read_text()) if previous.exists() else []
    used = sum(r["usage"].get("totalTokens", 0) for r in history)
    limit = BUDGET - used if BUDGET else None
    if (limit is not None and limit <= 0) or (root / "cancel").exists():
        return dict(
            model=model,
            code=1,
            reason="cancelled" if (root / "cancel").exists() else "budget",
            steps=0,
            missing=0,
            usage={},
            seconds=0,
        )
    req = dict(
        model=model,
        task=prompt,
        session=session,
        cli=cli,
        patch=patch,
        limit=limit,
        timeout=TIMEOUT,
        idle_timeout=IDLE_TIMEOUT,
        queue_timeout=QUEUE_TIMEOUT,
        textOnly=not (root / "task.json").exists(),
    )
    backend = select_backend()
    if session and history:
        prior = history[-1]
        if prior.get("session") != session or prior.get("model") != model:
            raise ValueError("Session or model changed")
        backend = {"acp": "acp", "direct": "direct", "dsh-headless-mcp": "headless"}[
            prior["backend"]
        ]
        if backend == "acp" and BUDGET:
            raise ValueError("Cannot resume ACP with a DSH budget")
    (root / "progress.json").unlink(missing_ok=True)
    # A job can span multiple member turns. Never recreate a removed lock.
    owner = root.parent.parent if root.parent.name == "team" else root
    try:
        os.utime(owner / "pending", follow_symlinks=False)
    except FileNotFoundError:
        pass
    if backend == "acp":
        path = Path(patch)
        config = json.loads(path.read_text())
        config.append(dict(id="acp", config=dict(provider="octopus", model=model)))
        path.write_text(json.dumps(config))
        return dispatch_acp(root, req)
    if backend == "direct":
        row = direct(root, req)
    else:
        # The Node lifecycle owns the entire child group, including cancellation.
        proc = subprocess.run(
            ["node", str(ADAPTER)],
            cwd=root / "work",
            input=json.dumps(req),
            text=True,
            capture_output=True,
            check=False,
        )
        if proc.returncode:
            return dict(
                model=model,
                backend="dsh-headless-mcp",
                code=1,
                reason="backend-error",
                steps=0,
                missing=1,
                usage={},
                seconds=0,
                cleanup=False,
            )
        row = json.loads(proc.stdout)
    row["summary"] = clean(row.get("summary", ""), 400)
    row["partial"] = bool(
        row["missing"]
        or not row["steps"]
        or row["reason"] in {"timeout", "cancelled", "budget", "backend-error"}
    )
    return row
