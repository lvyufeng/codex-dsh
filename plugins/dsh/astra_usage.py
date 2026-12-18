"""Opt-in local Astra accounting. Persist only bounded, anonymous aggregates."""

from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time

WINDOW = 3600
PER_THREAD = 32 * 1024 * 1024
MAX_BYTES = 128 * 1024 * 1024
OP = r"(submit|swarm|batch|followup|evidence|result|cancel|dashboard)"
NATIVE = re.compile("mcp__dsh__dsh_" + OP)
# Match a call as a unit (including bracket access) before skipping JS literals.
TOKENS = re.compile(
    r"""\btools(?:\.|\[['"])mcp__dsh__dsh_""" + OP + r"""(?:['"]\])?\s*\("""
    r"""|//[^\n]*|/\*[\s\S]*?(?:\*/|$)|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`"""
    r"""|\b(ALL_TOOLS)\s*\.\s*(?:filter|find|some|map)\s*\("""
)
DISPATCH = {"submit", "swarm", "batch"}
JOBS = re.compile(r"\brun-[a-z0-9_-]{8}\b")
FIELDS = (
    "requests",
    "uncached",
    "cached",
    "output",
    "tool_calls",
    "dispatches",
    "invalid_dispatches",
    "missing_results",
    "linked_dispatches",
    "confirmed_turns",
    "confirmed_tokens",
    "idle_resumes",
    "idle_uncached",
    "compactions",
    "support",
    "lookups",
    "sessions",
    "delegating",
    "matched_jobs",
    "indirect",
    "complete",
    "delegated_turns",
    "turn_tokens",
    "delegated_tokens",
    "returned_turns",
    "after_tokens",
    "after_requests",
    "after_uncached",
    "after_output",
    "after_cold_uncached",
    "after_text_turns",
    "after_text_tokens",
    "lookup_chars",
    "waits",
    "short_waits",
    "long_requests",
    "cold_requests",
    "cold_uncached",
    "cold_resumes",
    "cold_resume_uncached",
)


def operations(e):
    direct = NATIVE.fullmatch(e.get("name", ""))
    if direct:
        return {direct[1]}, False
    script = e.get("input") or e.get("arguments") or ""
    if not isinstance(script, str) or "dsh" not in script.lower():
        return set(), False
    calls = set()
    lookup = False
    for match in TOKENS.finditer(script):
        if match[1]:
            calls.add(match[1])
        if match[2]:
            lookup = True
    return calls, lookup


def measure(lines, since, now, submitted=None, *, job_modes=None):
    """Use completed turns only for attribution. Count every in-window token delta once."""
    submitted = submitted or {}
    job_modes = job_modes or {}
    totals = Counter()
    previous = None
    completed = resuming = False
    ended = None
    pending = {}
    observed = set()
    outstanding = set()
    decoder = json.JSONDecoder()
    yielded = {}
    turn = None
    for line in lines:
        if not any(
            k in line
            for k in (
                b"token_count",
                b'"compacted"',
                b"function_call",
                b"custom_tool_call",
                b"task_started",
                b"task_complete",
                b"turn_aborted",
            )
        ):
            continue
        try:
            obj = json.loads(line)
            e = obj["payload"]
            event = "compacted" if obj.get("type") == "compacted" else e["type"]
            t = datetime.fromisoformat(
                obj["timestamp"].replace("Z", "+00:00")
            ).timestamp()
            # Keep boundary state across the reporting window without charging
            # requests outside it. An absent predecessor gives no resume evidence.
            if event == "task_complete":
                completed, resuming = True, False
                ended = t
            elif event == "task_started":
                resuming, completed = completed, False
            elif event == "turn_aborted":
                completed = resuming = False
            if event == "token_count":
                info = e.get("info") or {}
                row = info.get("last_token_usage")
                if not row:
                    continue
                cumulative = info.get("total_token_usage")
                if cumulative and previous == cumulative:
                    continue
                previous = cumulative
                resumed, resuming = resuming, False
                if not since <= t < now:
                    continue
                inp = int(row["input_tokens"])
                cached = int(row["cached_input_tokens"])
                out = int(row["output_tokens"])
                if not 0 <= cached <= inp or out < 0:
                    continue
                cold = inp >= 65536 and cached * 10 <= inp
                if inp >= 65536:
                    totals["long_requests"] += 1
                    if cold:
                        totals.update(cold_requests=1, cold_uncached=inp - cached)
                        if resumed:
                            if ended is not None and t - ended >= 3600:
                                totals.update(
                                    idle_resumes=1, idle_uncached=inp - cached
                                )
                            totals.update(
                                cold_resumes=1, cold_resume_uncached=inp - cached
                            )
                totals.update(
                    requests=1, uncached=inp - cached, cached=cached, output=out
                )
                if turn is not None:
                    turn.update(tokens=inp - cached + out, requests=1)
                    if turn["returned"]:
                        turn["after_output"] += out
                        if cold:
                            turn["after_cold_uncached"] += inp - cached
                continue
            if not since <= t < now:
                continue
            if event == "compacted":
                totals["compactions"] += 1
            if event == "task_started":
                turn = Counter()
                outstanding.clear()
                pending.clear()
                yielded.clear()
            elif event in ("task_complete", "turn_aborted"):
                if event == "task_complete" and turn and turn["requests"]:
                    totals.update(complete=1, turn_tokens=turn["tokens"])
                    if turn["confirmed"]:
                        totals.update(
                            confirmed_turns=1, confirmed_tokens=turn["tokens"]
                        )
                    if turn["dispatch"]:
                        totals.update(
                            delegated_turns=1, delegated_tokens=turn["tokens"]
                        )
                        if turn["returned"]:
                            after = turn["tokens"] - turn["at_return"]
                            totals.update(
                                returned_turns=1,
                                after_tokens=after,
                                after_requests=turn["requests"] - turn["at_request"],
                                after_uncached=after - turn["after_output"],
                                after_output=turn["after_output"],
                                after_cold_uncached=turn["after_cold_uncached"],
                                after_text_turns=int(turn["text_only"]),
                                after_text_tokens=after if turn["text_only"] else 0,
                            )
                turn = None
                pending.clear()
                yielded.clear()
            elif event in ("custom_tool_call", "function_call"):
                totals["tool_calls"] += 1
                if e.get("name") == "wait" and e.get("call_id"):
                    args = e.get("arguments") or {}
                    if isinstance(args, str):
                        args = json.loads(args)
                    original = yielded.pop(args.get("cell_id"), None)
                    if original:
                        if original[1] or original[2]:
                            totals["waits"] += 1
                            if (args.get("yield_time_ms") or 10000) < 10000:
                                totals["short_waits"] += 1
                        pending[e["call_id"]] = original
                        continue
                calls, lookup = operations(e)
                dispatch = bool(calls & DISPATCH)
                support = bool(calls - DISPATCH)
                totals.update(
                    dispatches=int(dispatch), support=int(support), lookups=int(lookup)
                )
                if dispatch and turn is not None:
                    turn["dispatch"] = 1
                    turn["returned"] = 0
                if e.get("call_id"):
                    pending[e["call_id"]] = (t, dispatch, support, lookup)
            elif event in ("custom_tool_call_output", "function_call_output"):
                entry = pending.pop(e.get("call_id"), None)
                if entry is None:
                    continue
                started, dispatch, support, lookup = entry
                output = e.get("output", "")
                if isinstance(output, list):
                    output = " ".join(
                        x["text"]
                        for x in output
                        if isinstance(x, dict) and isinstance(x.get("text"), str)
                    )
                if not isinstance(output, str):
                    continue
                cell = re.search(
                    r"Script running with cell ID ([A-Za-z0-9:_-]+)", output
                )
                if cell:
                    yielded[cell[1]] = entry
                if lookup:
                    totals["lookup_chars"] += len(output)
                if "run-" not in output:
                    if dispatch and not cell:
                        clean = output.replace(chr(92) + '"', '"')
                        if re.search(r'"status"\s*:\s*"invalid"', clean):
                            totals["invalid_dispatches"] += 1
                        else:
                            totals["missing_results"] += 1
                    continue
                states = {}
                for match in re.finditer(r'\{\s*"', output):
                    try:
                        obj, _ = decoder.raw_decode(output, match.start())
                    except (ValueError, RecursionError):
                        continue
                    if isinstance(obj.get("result"), str):
                        try:
                            decoded = json.loads(obj["result"])
                        except (ValueError, RecursionError):
                            continue
                        for item in decoded if isinstance(decoded, list) else [decoded]:
                            if (
                                isinstance(item, dict)
                                and isinstance(item.get("id"), str)
                                and item["id"] in submitted
                                and isinstance(item.get("status"), str)
                            ):
                                states[item["id"]] = item["status"]
                    if (
                        isinstance(obj.get("id"), str)
                        and obj["id"] in submitted
                        and isinstance(obj.get("status"), str)
                    ):
                        states[obj["id"]] = obj["status"]
                hits = set(states)
                linked = {
                    j
                    for j in hits - observed
                    if started - 1 <= submitted[j] <= t and not (lookup or support)
                }
                if linked:
                    observed.update(linked)
                    totals["matched_jobs"] += len(linked)
                    totals["linked_dispatches"] += 1
                    if turn is not None:
                        turn["confirmed"] = 1
                    if not dispatch:
                        totals.update(dispatches=1, indirect=1)
                        if turn is not None:
                            turn["returned"] = 0
                    if turn is not None:
                        turn["dispatch"] = 1
                if turn is not None and turn["dispatch"]:
                    outstanding.update(linked)
                    if dispatch:
                        outstanding.update(hits & observed)
                    finished = {
                        j
                        for j in outstanding & hits
                        if states[j]
                        in (
                            "completed",
                            "review",
                            "unverified",
                            "blocked",
                            "cancelled",
                            "failed",
                            "escalate",
                        )
                    }
                    outstanding.difference_update(finished)
                    if outstanding or not finished:
                        continue
                    turn["returned"] = 1
                    turn["at_return"] = turn["tokens"]
                    turn["at_request"] = turn["requests"]
                    turn["after_output"] = turn["after_cold_uncached"] = 0
                    turn["text_only"] = all(job_modes.get(j) == "text" for j in hits)
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError):
            continue
    if totals["requests"]:
        totals.update(sessions=1, delegating=int(totals["dispatches"] > 0))
    return totals


def summary(rows):
    totals = Counter()
    sessions = []
    for row in rows:
        totals.update(row)
        if row["sessions"]:
            sessions.append(
                {k: row[k] for k in FIELDS if k not in ("sessions", "delegating")}
            )
    sessions.sort(key=lambda r: r["uncached"] + r["output"], reverse=True)
    return {**{k: totals[k] for k in FIELDS}, "breakdown": sessions}


def snapshot(home, now=None, *, submitted=None, observer="", job_modes=None):
    """Measure the most recent hour of primary Astra rollouts. Bounded reads."""
    home = Path(home).resolve()
    now = int(time.time() if now is None else now)
    dbpath = home / "state_5.sqlite"
    if not dbpath.is_file():
        return None
    frames = []
    others = []
    partial = False
    budget = MAX_BYTES
    db = sqlite3.connect(dbpath.as_uri() + "?mode=ro", uri=True, timeout=1)
    try:
        has_id = any(row[1] == "id" for row in db.execute("PRAGMA table_info(threads)"))
        field = "id" if has_id else "NULL"
        rows = db.execute(
            f"""SELECT rollout_path,{field} FROM threads
           WHERE updated_at>=? AND model LIKE '%astra%' AND agent_role IS NULL
           ORDER BY updated_at DESC LIMIT 65""",
            (now - WINDOW,),
        ).fetchall()
    finally:
        db.close()
    for name, ident in rows[:64]:
        if not budget:
            partial = True
            break
        try:
            path = Path(name).resolve()
            if (
                not any(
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
                    f.readline(take)
                    first = f.tell()
                    try:
                        partial |= (
                            datetime.fromisoformat(
                                json.loads(f.readline(size - first))[
                                    "timestamp"
                                ].replace("Z", "+00:00")
                            ).timestamp()
                            > now - WINDOW
                        )
                    except (ValueError, KeyError, TypeError, AttributeError):
                        partial = True
                    f.seek(first)
                totals = measure(f, now - WINDOW, now, submitted, job_modes=job_modes)
            frames.append(totals)
            if not ident or hashlib.sha256(ident.encode()).hexdigest() != observer:
                others.append(totals)
        except (OSError, TypeError, RuntimeError):
            partial = True
    result = dict(at=now, partial=partial or len(rows) > 64, **summary(frames))
    if observer and has_id:
        result["others"] = summary(others)
    return result
