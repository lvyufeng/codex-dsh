"""Summarize worker costs and propose changes for a separate holdout trial."""

from collections import Counter
import json
from projects import JOBS as LAB


def read(path):
    return json.loads(path.read_text())


def collect():
    costs = Counter()
    reasons = Counter()
    tasks = []
    backends = {}
    text_usage = Counter()
    partial = []
    for root in sorted(LAB.glob("run-*/")):
        if (root / "pending").exists():
            continue
        if (root / "answer.json").exists():
            for row in read(root / "attempts.json"):
                text_usage.update(row["usage"])
            if read(root / "answer.json").get("partial"):
                partial.append(root.name)
            continue
        if not (root / "summary.json").exists():
            continue
        result = read(root / "summary.json")
        task = read(root / "task.json")
        rows = read(root / "attempts.json")
        for row in rows:
            costs.update(row["usage"])
            key = row.get("backend", "direct") + "/" + row["model"]
            backends.setdefault(key, Counter()).update(row["usage"])
            reasons.update([row["reason"]])
        if not result["usage_complete"]:
            partial.append(root.name)
        tasks.append(
            dict(
                name=root.name,
                base=task["base"],
                workspace=task["workspace"],
                mode=task["mode"],
                test=task["test"],
                models=sorted({r["model"] for r in rows}),
                seconds=round(sum(r["seconds"] for r in rows), 2),
                **result,
            )
        )
    proposals = []
    if reasons["max-tokens"]:
        proposals.append(
            "On a held-out complex task, compare a bounded function-level edit against a whole-file assignment. Keep the verifier fixed."
        )
    if any(t["status"] == "escalate" for t in tasks):
        proposals.append(
            "Inspect escalations for missing API contracts. Compare including relevant function signatures in a fresh task before increasing the retry budget."
        )
    return {
        "tasks": tasks,
        "reported_usage": costs,
        "patch_usage_by_backend": backends,
        "standalone_usage": text_usage,
        "incomplete_usage": partial,
        "reasons": reasons,
        "review": sum(t["status"] == "review" for t in tasks),
        "proposals_pending_review": proposals,
    }


if __name__ == "__main__":
    print(json.dumps(collect(), indent=2))
