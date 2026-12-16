"""Opt-in local Astra accounting. Never persist conversation text or thread IDs."""

from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
import time

WINDOW = 3600
PER_THREAD = 32 * 1024 * 1024
MAX_BYTES = 128 * 1024 * 1024
CALL = re.compile(
    r"""\btools(?:\.|\[['"])mcp__dsh__dsh_(submit|swarm|batch|followup|evidence|result|cancel|dashboard)(?:['"]\])?\s*\("""
)
NATIVE = re.compile(
    r"mcp__dsh__dsh_(submit|swarm|batch|followup|evidence|result|cancel|dashboard)"
)
DISPATCH = {"submit", "swarm", "batch"}


def measure(lines, since, now):
    totals = Counter()
    previous = None
    for line in lines:
        if (
            b"token_count" not in line
            and b"function_call" not in line
            and b"custom_tool_call" not in line
        ):
            continue
        try:
            obj = json.loads(line)
            e = obj["payload"]
            event = e["type"]
            t = datetime.fromisoformat(
                obj["timestamp"].replace("Z", "+00:00")
            ).timestamp()
            if event == "token_count":
                info = e.get("info") or {}
                row = info.get("last_token_usage")
                if not row:
                    continue
                cumulative = info.get("total_token_usage")
                if cumulative and previous == cumulative:
                    continue
                previous = cumulative
                if not since <= t < now:
                    continue
                inp = int(row["input_tokens"])
                cached = int(row["cached_input_tokens"])
                out = int(row["output_tokens"])
                if not 0 <= cached <= inp or out < 0:
                    continue
                totals.update(
                    requests=1, uncached=inp - cached, cached=cached, output=out
                )
            elif event in ("custom_tool_call", "function_call") and since <= t < now:
                totals["tool_calls"] += 1
                script = e.get("input", "") or e.get("arguments", "")
                direct = NATIVE.fullmatch(e.get("name", ""))
                calls = [direct[1]] if direct else CALL.findall(script)
                if any(op in DISPATCH for op in calls):
                    totals["dispatches"] += 1
                if any(op not in DISPATCH for op in calls):
                    totals["support"] += 1
                if "ALL_TOOLS" in script and "dsh" in script.lower() and not calls:
                    totals["lookups"] += 1
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError):
            continue
    if totals["requests"]:
        totals["sessions"] = 1
        totals["delegating"] = int(totals["dispatches"] > 0)
    return totals


def snapshot(home, now=None):
    """Measure the most recent hour of primary Astra rollouts. Bounded reads."""
    home = Path(home).resolve()
    now = int(time.time() if now is None else now)
    dbpath = home / "state_5.sqlite"
    if not dbpath.is_file():
        return None
    totals = Counter()
    partial = False
    budget = MAX_BYTES
    db = sqlite3.connect(dbpath.as_uri() + "?mode=ro", uri=True, timeout=1)
    try:
        rows = db.execute(
            """SELECT rollout_path FROM threads
           WHERE updated_at>=? AND model LIKE '%astra%' AND agent_role IS NULL
           ORDER BY updated_at DESC LIMIT 65""",
            (now - WINDOW,),
        ).fetchall()
    finally:
        db.close()
    for (name,) in rows[:64]:
        if not budget:
            partial = True
            break
        try:
            path = Path(name).resolve()
            if (
                path.parent == home
                or not any(
                    path.is_relative_to(home / sub)
                    for sub in ("sessions", "archived_sessions")
                )
                or path.suffix != ".jsonl"
            ):
                partial = True
                continue
            with path.open("rb") as f:
                size = f.seek(0, 2)
                take = min(size, PER_THREAD, budget)
                budget -= take
                f.seek(size - take)
                if size > take:
                    f.readline()
                    first = f.tell()
                    try:
                        partial |= (
                            datetime.fromisoformat(
                                json.loads(f.readline())["timestamp"].replace(
                                    "Z", "+00:00"
                                )
                            ).timestamp()
                            > now - WINDOW
                        )
                    except (ValueError, KeyError, TypeError, AttributeError):
                        partial = True
                    f.seek(first)
                totals.update(measure(f, now - WINDOW, now))
        except (OSError, TypeError, RuntimeError):
            partial = True
    return dict(
        at=now,
        partial=partial or len(rows) > 64,
        **{
            key: totals[key]
            for key in (
                "requests",
                "uncached",
                "cached",
                "output",
                "tool_calls",
                "dispatches",
                "support",
                "lookups",
                "sessions",
                "delegating",
            )
        },
    )
