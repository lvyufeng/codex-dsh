"""Read bounded DSH results in the current Astra session. No model calls."""

import argparse
import json
import re

from projects import resolve_job as resolve


def read(path):
    return json.loads(path.read_text())


def clean(value, limit):
    text = " ".join(str(value).split())
    text = re.sub(
        r"https?://\S+|(?i:bearer|password|secret|api[_-]?key|token)\s*[:= ]\s*\S+",
        "[redacted]",
        text,
    )
    return text if len(text) <= limit else text[: limit - 1] + "…"


def evidence(result):
    text = result.get("tail", "")
    errors = [s.strip() for s in text.splitlines() if s.startswith("E ")]
    names = [
        s.split("::")[-1]
        for s in text.splitlines()
        if s.startswith(("FAILED ", "ERROR "))
    ]
    return clean(" ".join(names[:1] + errors[:2]) or text, 190)


def brief(root):
    report = read(root / "summary.json")
    rows = read(root / "attempts.json")
    before = read(root / "baseline.json")
    last = rows[-1] if rows else {}
    result = last.get("test", {})
    status = report["status"]
    path = root / (
        "candidate.patch"
        if status in {"review", "unverified"}
        else f"{len(rows)}.patch"
    )
    patch = path.read_text() if path.is_file() else ""
    if status in {"unverified", "review"} and (
        not patch
        or (status == "review" and result.get("code") != 0)
        or (status == "review" and result.get("passed") != report["expected"])
        or last.get("reason") != "completed"
        or last.get("code") != 0
        or last.get("blocked")
    ):
        status = "inconsistent"
    lines = patch.splitlines()
    names = [s[6:] for s in lines if s.startswith("+++ b/")]
    packet = dict(id=root.name, status=status)
    strategies = [r["retry_strategy"] for r in rows[:-1] if r.get("retry_strategy")]
    if strategies:
        packet["rework"] = strategies
    if last.get("swarm"):
        packet["members"] = last["swarm"]
        if last.get("metrics"):
            packet["metrics"] = last["metrics"]
        if last.get("review") == "PASS":
            packet["review"] = "PASS"
        if last.get("reviews"):
            packet["reports"] = last["reviews"]
    if result and result.get("code") == 0 and status == "review":
        prior = "?" if report.get("auto_unavailable") else before["passed"]
        packet["tests"] = f"{prior}->{result['passed']}/{report['expected']}"
    elif result:
        packet["tests"] = f"{result['passed']}/{report['expected'] or '?'}"
    if report.get("examples"):
        packet["examples"] = report["examples"]
    if any(
        check.get("environment_retry")
        for check in [
            before or {},
            result or {},
            last.get("regression") or {},
            last.get("self_tests") or {},
        ]
    ):
        packet["environment_retry"] = True
    if "compile" in last:
        packet["compile"] = {0: "PASS", 2: "FAIL"}.get(last["compile"], "unavailable")
    if last.get("regression"):
        reg = last["regression"]
        packet["original_tests"] = dict(
            passed=reg["passed"], failed=reg["failed"], code=reg["code"]
        )
    if last.get("self_tests"):
        own = last["self_tests"]
        packet["self_tests"] = {
            "passed": own["passed"],
            "failed": own["failed"],
            "code": own["code"],
        }
    if report.get("frozen_dependencies"):
        packet["frozen_dependencies"] = report["frozen_dependencies"]
    if report.get("matched_tests"):
        packet["auto_tests"] = clean(", ".join(report["matched_tests"]), 130)
    if report.get("auto_unavailable"):
        packet["verification"] = "baseline unavailable"
    if "build" in result:
        packet["checks"] = packet.pop("tests", None)
        packet["build"] = "PASS" if result["build"] == 0 else "FAIL"
    if (root / "checkout.json").exists() and status in {"review", "unverified"}:
        packet["worktree"] = read(root / "checkout.json")["path"]
        packet["omitted"] = read(root / "task.json")["project"]["omitted"]
    if patch:
        if status in {"review", "unverified"} and len(patch.encode()) <= 1000:
            packet["diff"] = patch
        else:
            packet.update(
                patch=path.name,
                files=clean(", ".join(names), 120),
                delta="+%d -%d"
                % (
                    sum(x.startswith("+") and not x.startswith("+++") for x in lines),
                    sum(x.startswith("-") and not x.startswith("---") for x in lines),
                ),
            )
    if status == "unverified" and last.get("syntax", {}).get("checked"):
        check = last["syntax"]
        packet["parsed"] = f"{check['checked']}/{check['changed']}"
    if last.get("summary") and not last.get("swarm") and "diff" not in packet and patch:
        packet["worker_claim"] = clean(last["summary"], 140)
    if status not in {"review", "unverified"}:
        packet["reason"] = (
            last.get("blocked")
            or report.get("stop")
            or ("tests failed" if result else last.get("reason", "baseline"))
        )
        if (root / "candidate.patch").is_file():
            packet["previous_candidate"] = "candidate.patch"
        packet["failure"] = (
            clean(last.get("feedback", ""), 190)
            if last.get("feedback") and (not result or report.get("examples"))
            else evidence(result or before)
        )
    return packet


def excerpt(root, kind, match, offset):
    packet = brief(root)
    if kind == "review":
        if packet["status"] not in {"review", "unverified"} or match or offset < 0:
            return {"error": "Review requires a candidate and an unfiltered offset"}
        body = (root / "candidate.patch").read_bytes().decode("utf-8")
        if offset >= len(body):
            return {"error": "Invalid review offset"}
        end = offset + 12000
        return dict(
            id=root.name,
            source=kind,
            text=body[offset:end],
            next=end if end < len(body) else None,
        )
    if kind == "test":
        task = read(root / "task.json")
        if not task["test"]:
            return {"error": "No independent test"}
        body = (root / "snapshot" / task["test"]).read_text()
    elif kind == "patch":
        if not (packet.get("patch") or packet.get("diff")):
            return {"error": "No patch"}
        body = packet.get("diff") or (root / packet["patch"]).read_text()
    else:
        rows = read(root / "attempts.json")
        last = rows[-1] if rows else {}
        body = (
            last.get("test", {}).get("tail")
            or last.get("feedback")
            or read(root / "baseline.json").get("tail", "")
        )
        if not body:
            return {"error": "No diagnostic"}
    lines = body.splitlines()
    if match:
        hits = [i for i, line in enumerate(lines) if match in line]
        chosen = sorted(
            {j for i in hits for j in range(max(i - 1, 0), min(len(lines), i + 2))}
        )
    else:
        chosen = list(range(len(lines)))
    snippet = []
    for i in chosen[offset : offset + 32]:
        line = f"{i + 1} {lines[i][:350]}"
        if sum(map(len, snippet)) + len(line) > 1450:
            break
        snippet.append(line)
    end = offset + len(snippet)
    return dict(
        id=root.name,
        source=kind,
        lines=snippet,
        next=end if end < len(chosen) else None,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="+")
    parser.add_argument("--show", choices=["test", "patch", "failure", "review"])
    parser.add_argument("--match", default="")
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    if (
        args.offset < 0
        or (args.show and len(args.ids) != 1)
        or (not args.show and (args.match or args.offset))
    ):
        parser.error("Use one run ID with --show and nonnegative offset")
    for name in args.ids:
        root = resolve(name)
        if (root / "pending").exists():
            data = {"id": name, "status": "running"}
        elif (root / "error.json").exists():
            data = read(root / "error.json")
        elif (root / "answer.json").exists():
            data = read(root / "answer.json")
        elif not (root / "summary.json").exists():
            data = {"id": name, "status": "unfinished"}
        else:
            data = (
                excerpt(root, args.show, args.match, args.offset)
                if args.show
                else brief(root)
            )
        print(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
