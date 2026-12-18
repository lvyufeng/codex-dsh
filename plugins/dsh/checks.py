"""Offline checks for edit tasks, using only parsers and never running the code."""

import json
import os
import re
import subprocess
import shutil
import yaml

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


def _distinct(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate key")
        result[k] = v
    return result


def _yaml_error(data):
    # Compose, never construct arbitrary YAML tags. Preserve scalar spelling.
    try:
        for doc in yaml.compose_all(data, Loader=yaml.SafeLoader):
            pending = [doc]
            seen = set()
            while pending:
                node = pending.pop()
                if id(node) in seen:
                    continue
                seen.add(id(node))
                if isinstance(node, yaml.MappingNode):
                    keys = set()
                    for k, v in node.value:
                        if isinstance(k, yaml.ScalarNode):
                            key = (k.tag, k.value)
                            if key in keys:
                                return f"duplicate YAML key at line {k.start_mark.line + 1}"
                            keys.add(key)
                        pending.extend([k, v])
                elif isinstance(node, yaml.SequenceNode):
                    pending.extend(node.value)
    except (yaml.YAMLError, ValueError, UnicodeError, RecursionError):
        return "invalid YAML source"


def _section_error(data):
    text = data.decode(errors="replace")
    prose = re.sub(r"(?ms)^ {0,3}(\x60{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$", "", text)
    links = re.findall(r"\]\(#([\w-]+)\)", prose)
    if not links:
        return None
    headings = re.findall(r"(?m)^ {0,3}#{1,6}[ \t]+(.+)$", prose)
    if not headings or re.search(r"(?m)^.+\n(?:=+|-+)$", prose):
        return None
    anchors = set(re.findall(r"""(?:name|id)=["']([\w-]+)["']""", text))
    for heading in headings:
        slug = re.sub(r"[^\w -]", "", heading.strip().lower()).replace(" ", "-")
        base = slug
        i = 0
        while slug in anchors:
            i += 1
            slug = f"{base}-{i}"
        anchors.add(slug)
    if any(link.lower() not in anchors for link in links):
        return "unresolved Markdown section"
    return None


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
            msg = markdown_error(data) or _section_error(data)
        elif lower.endswith((".yaml", ".yml")):
            msg = _yaml_error(data)
        elif lower.endswith(".json"):
            try:
                json.loads(data, object_pairs_hook=_distinct)
            except json.JSONDecodeError as exc:
                msg = f"JSON syntax error at line {exc.lineno} column {exc.colno}"
            except (ValueError, UnicodeError, TypeError, RecursionError):
                msg = "invalid JSON source or duplicate key"
        elif lower.endswith((".sh", ".bash")):
            parsed = _run(["bash", "-n"], data)
            ran = parsed is not None
            if parsed is False:
                msg = "bash syntax error"
            elif parsed and shutil.which("shellcheck", path=_ENV["PATH"]):
                valid = _run(
                    ["shellcheck", "--norc", "--severity=error", "--shell=bash", "-"],
                    data,
                )
                if valid is False:
                    msg = "ShellCheck reported a shell error"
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


def reference_errors(changed, files):
    """Check only local targets present in the frozen selection; never fetch links."""
    import posixpath

    errors = []
    for name, data in changed.items():
        if not name.endswith((".md", ".json", ".yaml", ".yml")):
            continue
        body = data.decode("utf-8", errors="replace")
        if name.endswith(".md"):
            prose = re.sub(
                r"(?ms)^ {0,3}(\x60{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$", "", body
            )
            for path, slug in re.findall(r"\]\(([^#\s()]+\.md)#([\w-]+)\)", prose)[
                :100
            ]:
                target = posixpath.normpath(
                    posixpath.join(posixpath.dirname(name), path)
                )
                if target not in files:
                    continue
                text = files[target].decode(errors="replace")
                headings = re.findall(r"(?m)^ {0,3}#{1,6}\s+(.+)$", text)
                anchors = {
                    re.sub(r"[^\w -]", "", x.lower().strip()).replace(" ", "-")
                    for x in headings
                }
                if slug.lower() not in anchors and not re.search(
                    r"""(?:name|id)=["']""" + re.escape(slug) + r"""["']""", text
                ):
                    errors.append(
                        _diag(name, "unresolved section in selected Markdown target")
                    )
                    break
        else:
            for path, pointer in re.findall(
                r"""["']?\$ref["']?\s*:\s*["']([^#'"\n]*\.json)#(/[^'"\n]*)["']""", body
            )[:100]:
                target = posixpath.normpath(
                    posixpath.join(posixpath.dirname(name), path)
                )
                if target not in files:
                    continue
                try:
                    value = json.loads(files[target])
                    for part in pointer[1:].split("/"):
                        key = part.replace("~1", "/").replace("~0", "~")
                        value = (
                            value[int(key)] if isinstance(value, list) else value[key]
                        )
                except (ValueError, IndexError, KeyError, TypeError, RecursionError):
                    errors.append(
                        _diag(name, "unresolved JSON pointer in selected target")
                    )
                    break
    return errors[:3]
