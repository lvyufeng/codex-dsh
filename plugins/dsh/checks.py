"""Offline checks for edit tasks, using only parsers and never running the code."""

import json
import os
import re
import subprocess

_ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C"}


def _diag(path, msg):
    return f"{path}: {msg}"[:200]


def _run(cmd, data):
    try:
        result = subprocess.run(
            cmd,
            input=data,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=_ENV,
            timeout=5,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None


def markdown_error(data):
    """Check fenced blocks in Markdown prose, ignoring content inside them."""
    fence = None
    for line_no, line in enumerate(data.splitlines(), 1):
        if fence:
            token, start = fence
            candidate = line.lstrip(b" ")
            if (
                len(line) - len(candidate) <= 3
                and candidate.startswith(token)
                and not candidate[len(token) :].lstrip(token[:1]).strip(b" \t")
            ):
                fence = None
        else:
            match = re.match(rb" {0,3}(```+|~~~+)(.*)", line)
            if match and not (match[1].startswith(b"`") and b"`" in match[2]):
                fence = (match[1], line_no)
    if fence:
        return f"unclosed Markdown fence at line {start}"


def syntax_errors(files: dict[str, bytes], checked=None) -> list[str]:
    errors = []
    for path, data in files.items():
        if not isinstance(data, (bytes, bytearray)):
            continue
        data = bytes(data)
        name = str(path)
        lower = name.lower()
        msg = None
        ran = True
        if lower.endswith(".py"):
            try:
                compile(data, name, "exec")
            except SyntaxError as exc:
                loc = f" at line {exc.lineno}" if exc.lineno else ""
                msg = f"Python syntax error{loc}"
            except (ValueError, UnicodeError, TypeError):
                msg = "invalid Python source"
        elif lower.endswith(".md"):
            msg = markdown_error(data)
        elif lower.endswith(".json"):
            try:
                json.loads(data)
            except json.JSONDecodeError as exc:
                msg = f"JSON syntax error at line {exc.lineno} column {exc.colno}"
            except (ValueError, UnicodeError, TypeError):
                msg = "invalid JSON source"
        elif lower.endswith(".sh"):
            parsed = _run(["bash", "-n"], data)
            ran = parsed is not None
            if parsed is False:
                msg = "bash syntax error"
        elif lower.endswith((".js", ".cjs", ".mjs")):
            if lower.endswith(".js"):
                modes = ("commonjs", "module")
            elif lower.endswith(".cjs"):
                modes = ("commonjs",)
            else:
                modes = ("module",)
            bad = 0
            valid = False
            for mode in modes:
                result = _run(["node", "--check", f"--input-type={mode}"], data)
                if result is True:
                    valid = True
                    break
                if result is False:
                    bad += 1
            ran = valid or bad == len(modes)
            if not valid and bad == len(modes):
                msg = "JavaScript syntax error"
        else:
            ran = False
        if ran and checked is not None:
            checked.append(name)
        if msg:
            errors.append(_diag(name, msg))
            if len(errors) == 3:
                break
    return errors
