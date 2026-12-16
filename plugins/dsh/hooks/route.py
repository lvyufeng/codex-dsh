"""Local routing hints. No network, model, shell, transcript or workspace access."""

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time

DIRECT = re.compile(
    r"(?:不要|禁止|别|不用|不允许|跳过|关闭|禁用)\s*(?:用|调用|使用|走|委派给)?\s*(?:codex[-_ ])?dsh"
    r"|(?:不要|禁止|别|不允许)委派|仅限本地|(?:do not|don't|never|skip|no|without)\s+"
    r"(?:(?:use|call|using)\s+)?(?:codex[-_ ])?(?:dsh|delegat\w*)\b",
    re.I,
)
WORK = re.compile(
    r"修复|修正|修改|优化|整理|重构|排查|实现|适配|编写|测试|更新|补齐|新增|检查|调研|开发|迁移|继续|批量|重命名"
    r"|\b(?:fix|edit|refactor|investigate|implement|build|add|rename|update|write|test|debug|optimize|review|migrate)\b",
    re.I,
)
# Recognize common direct edits. Avoid logs, generated artifacts and test commands.
WRITE = re.compile(
    r"(?:^|[;&|\n])\s*(?:apply_patch\b|(?:sed|perl)\s+-[a-zA-Z]*i\S*\s|"
    r"(?:cat|printf|echo)\b[^\n;]*?\s>{1,2}\s*|tee\s+(?:-a\s+)?)"
    r"[^\n;]*?\.(?:py|rs|[cm]?[jt]sx?|cc?|cpp|h|go|java|sh|md|toml|ya?ml|html|css)(?=[\s'\";]|$)"
    r"|(?:^|[;&|\n])\s*apply_patch\b|\.write_(?:text|bytes)\("
)
ATTEMPT = re.compile(r"mcp__dsh__dsh_(?:submit|batch|swarm|followup|result)")
HINT = (
    "Plan and set acceptance criteria. Delegate eligible investigation, edits and tests "
    "via native DSH MCP first. Retain critical decisions and independent verification."
)
DENY = (
    "Delegate this work first via native dsh_submit or dsh_swarm. "
    "For user opt-out, restricted data, unavailable tools, essential direct work or "
    "takeover, proceed locally. This reminder fires once per turn."
)


def route(event, data):
    name = event.get("hook_event_name")
    turn = event.get("turn_id")
    session = event.get("session_id")
    if not (session and turn and data):
        return {}
    key = hashlib.sha256(f"{session}\0{turn}".encode()).hexdigest()
    folder = Path(data) / "routing"
    marker = folder / key
    if name == "UserPromptSubmit":
        prompt = event.get("prompt", "")
        if DIRECT.search(prompt):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            marker.touch(mode=0o600)
        elif WORK.search(prompt) and not marker.exists():
            return {
                "hookSpecificOutput": {"hookEventName": name, "additionalContext": HINT}
            }
        return {}
    if name != "PreToolUse" or marker.exists():
        return {}
    tool = event.get("tool_name", "")
    attempt = ATTEMPT.fullmatch(tool)
    if not attempt and tool != "apply_patch":
        if tool != "Bash":
            return {}
        command = event.get("tool_input", {}).get("command", "")
        if not WRITE.search(command[:16384]):
            return {}
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        marker.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        return {}
    if not attempt:
        return {
            "hookSpecificOutput": {
                "hookEventName": name,
                "permissionDecision": "deny",
                "permissionDecisionReason": DENY,
            }
        }
    return {}


def main():
    try:
        data = os.environ.get("PLUGIN_DATA")
        event = json.load(sys.stdin)
        result = route(event, data)
        if data and event.get("hook_event_name") == "UserPromptSubmit":
            folder = Path(data) / "routing"
            if folder.is_dir():
                cutoff = time.time() - 86400
                for path in folder.iterdir():
                    if (
                        re.fullmatch("[0-9a-f]{64}", path.name)
                        and path.lstat().st_mtime < cutoff
                    ):
                        path.unlink(missing_ok=True)
        print(json.dumps(result))
    except (OSError, AttributeError, ValueError, TypeError):
        print("{}")


if __name__ == "__main__":
    main()
