#!/usr/bin/python3 -B
"""Run the same bounded DSH jobs from any project or a chat without MCP."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys

import controller


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="start the installed MCP server")
    swarm = commands.add_parser(
        "swarm", help="read one goal and 2-4 member assignments as JSON from stdin"
    )
    swarm.add_argument("--wait", type=int, default=controller.WAIT, dest="wait_seconds")
    batch = commands.add_parser(
        "batch", help="read 1-4 independent JSON tasks from stdin"
    )
    batch.add_argument("--wait", type=int, default=controller.WAIT, dest="wait_seconds")
    submit = commands.add_parser("submit", help="read a task from stdin or --task")
    submit.add_argument("--workspace", default=str(Path.cwd()))
    submit.add_argument("--base", default="WORKTREE")
    submit.add_argument(
        "--isolation", choices=["snapshot", "project"], default="snapshot"
    )
    submit.add_argument("--share-project", action="store_true")
    submit.add_argument("--build-target", default="")
    submit.add_argument(
        "--mode", choices=["auto", "edit", "repair", "inspect"], default="auto"
    )
    submit.add_argument(
        "--model",
        choices=["deepseek-v4.1-flash", "minimax-m4"],
        default="deepseek-v4.1-flash",
    )
    for flag in ("file", "create", "context", "support"):
        submit.add_argument(
            "--" + flag, action="append", dest="files" if flag == "file" else flag
        )
    submit.add_argument("--test", default="")
    submit.add_argument("--select", default="")
    follow = commands.add_parser("followup")
    for cmd in [submit, follow]:
        cmd.add_argument("--task")
        cmd.add_argument(
            "--wait", type=int, default=controller.WAIT, dest="wait_seconds"
        )
    wait = commands.add_parser("result")
    wait.add_argument("--wait", type=int, default=controller.WAIT, dest="wait_seconds")
    evidence = commands.add_parser("evidence")
    wait.add_argument("job", nargs="+")
    for cmd in [follow, evidence, commands.add_parser("cancel")]:
        cmd.add_argument("job")
    evidence.add_argument("source", choices=["test", "failure", "patch"])
    evidence.add_argument("--match", default="")
    evidence.add_argument("--offset", type=int, default=0)
    opts = vars(parser.parse_args())
    operation = opts.pop("command")
    if operation != "serve" and os.environ.get("CODEX_THREAD_ID"):
        raise ValueError(
            "Use native DSH MCP tools in Codex. If unavailable, continue locally without retrying the CLI."
        )
    if operation == "result" and len(opts["job"]) == 1:
        opts["job"] = opts["job"][0]
    if operation == "serve":
        config = Path.home() / ".config/codex-dsh/mcp-python"
        python = config.read_text().strip() if config.exists() else sys.executable
        os.execv(
            python, [python, "-B", str(Path(__file__).resolve().with_name("server.py"))]
        )
    if operation in {"submit", "followup"} and opts["task"] is None:
        opts["task"] = sys.stdin.read()
    if operation == "swarm":
        plan = json.load(sys.stdin)
        if (
            not isinstance(plan, dict)
            or "task" not in plan
            or "members" not in plan
            or set(plan)
            - set(
                "task members review team reset_team workspace context test select support base model isolation share_project build_target review_model".split()
            )
        ):
            raise ValueError("Expected a swarm plan with task and members")
        plan.setdefault("workspace", str(Path.cwd()))
        opts.update(plan)
    if operation == "batch":
        items = json.load(sys.stdin)
        if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
            raise ValueError("Expected a JSON array of submissions")
        for item in items:
            item.setdefault("workspace", str(Path.cwd()))
        opts["items"] = items
    result = getattr(controller, "dsh_" + operation)(**opts)
    print(
        asyncio.run(result)
        if operation in {"submit", "followup", "result", "batch", "swarm"}
        else result
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError, RuntimeError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)[:240]}))
        sys.exit(1)
