"""Routing hook coverage: prompts, opt-out, one-shot denial, scope, data hygiene."""

import re

from hooks.route import DENY, HINT, route


def event(name, **fields):
    return {"hook_event_name": name, "session_id": "s1", "turn_id": "t1", **fields}


def bash(command, **fields):
    return event(
        "PreToolUse", tool_name="Bash", tool_input={"command": command}, **fields
    )


def denied(result):
    return result.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"


def test_prompts_hint_until_opt_out(tmp_path):
    hint = route(event("UserPromptSubmit", prompt="please fix the parser"), tmp_path)
    assert hint["hookSpecificOutput"]["additionalContext"] == HINT
    assert route(event("UserPromptSubmit", prompt="hello there"), tmp_path) == {}
    for prompt in ("不要用 dsh", "do not use dsh"):
        assert route(event("UserPromptSubmit", prompt=prompt), tmp_path) == {}
    assert route(bash("echo x > a.py"), tmp_path) == {}


def test_first_direct_write_denied_once(tmp_path):
    first = route(bash("sed -i s/a/b/ a.py"), tmp_path)["hookSpecificOutput"]
    assert (first["permissionDecision"], first["permissionDecisionReason"]) == (
        "deny",
        DENY,
    )
    assert route(bash("sed -i s/a/b/ a.py"), tmp_path) == {}


def test_sessions_and_turns_are_independent(tmp_path):
    assert denied(route(bash("cat a > b.py"), tmp_path))
    assert denied(route(bash("cat a > b.py", session_id="s2"), tmp_path))
    assert denied(route(bash("cat a > b.py", turn_id="t2"), tmp_path))
    assert route(bash("cat a > b.py"), tmp_path) == {}


def test_native_dispatch_attempts_allow_writes(tmp_path):
    for tool in ("mcp__dsh__dsh_submit", "mcp__dsh__dsh_swarm", "mcp__dsh__dsh_result"):
        assert route(event("PreToolUse", tool_name=tool), tmp_path) == {}
    assert route(bash("echo x > a.py"), tmp_path) == {}


def test_read_only_commands_have_no_effect(tmp_path):
    for command in (
        "ls -la",
        "git status",
        "pytest -q",
        "grep -rn TODO src",
        "cat a.py",
    ):
        assert route(bash(command), tmp_path) == {}
    assert route(event("PreToolUse", tool_name="Read"), tmp_path) == {}
    assert not (tmp_path / "routing").exists()


def test_data_contains_no_command_text(tmp_path):
    command = "echo secret-token > leak.py"
    assert denied(route(bash(command), tmp_path))
    files = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert files and all(b"secret-token" not in path.read_bytes() for path in files)
    assert all(re.fullmatch(r"[0-9a-f]{64}", path.name) for path in files)


def test_packaged_hook_contract(tmp_path):
    import json
    import os
    from pathlib import Path
    import subprocess

    plugin = Path(__file__).resolve().parents[1] / "plugins/dsh"
    groups = json.loads((plugin / "hooks/hooks.json").read_text())["hooks"]

    def send(payload):
        group = groups[payload["hook_event_name"]][0]
        if "matcher" in group:
            assert re.fullmatch(group["matcher"], payload["tool_name"])
        hook = group["hooks"][0]
        proc = subprocess.run(
            ["sh", "-c", hook["command"]],
            cwd=tmp_path,
            env=dict(os.environ, PLUGIN_ROOT=str(plugin), PLUGIN_DATA=str(tmp_path)),
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=True,
            timeout=hook["timeout"],
        )
        return json.loads(proc.stdout)

    assert (
        send(event("UserPromptSubmit", prompt="修复代码"))["hookSpecificOutput"][
            "additionalContext"
        ]
        == HINT
    )
    edit = event("PreToolUse", tool_name="apply_patch")
    assert denied(send(edit)) and not send(edit)
    for tool in ("submit", "swarm", "batch", "followup", "result"):
        assert not send(
            event("PreToolUse", tool_name="mcp__dsh__dsh_" + tool, turn_id=tool)
        )
        assert not send(dict(edit, turn_id=tool))
    assert not send(bash("python -m pytest", turn_id="read"))
    assert denied(send(dict(edit, turn_id="read")))
    assert not send(dict(edit, turn_id=None))
