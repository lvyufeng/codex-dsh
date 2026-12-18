import json
import sqlite3
from datetime import datetime, timezone
import astra_usage


def test_local_only_and_deduplication(tmp_path):
    home = tmp_path / "sessions"
    home.mkdir()
    db = sqlite3.connect(tmp_path / "state_5.sqlite")
    db.execute(
        "create table threads (rollout_path text, updated_at int, agent_role text,model text)"
    )
    stamp = datetime.now(timezone.utc)

    def line(**e):
        return json.dumps(dict(timestamp=stamp.isoformat(), payload=e)) + "\n"

    u = dict(
        input_tokens=200,
        cached_input_tokens=170,
        output_tokens=22,
        reasoning_output_tokens=10,
    )
    report = line(
        type="token_count", info=dict(last_token_usage=u, total_token_usage=u)
    )
    log = (
        report
        + report
        + line(
            type="custom_tool_call",
            input="await tools.mcp__dsh__dsh_swarm({task:'PRIVATE'})",
        )
        + line(
            type="custom_tool_call",
            input="ALL_TOOLS.find(t=>t.name=='mcp__dsh__dsh_swarm')",
        )
        + line(type="custom_tool_call", input="tools.mcp__dsh__dsh_result({})")
    )
    for n, role, model in [
        (1, None, "gpt-astra"),
        (2, "worker", "gpt-astra"),
        (3, None, "other"),
    ]:
        path = home / f"{n}.jsonl"
        path.write_text(log)
        db.execute(
            "INSERT INTO threads VALUES(?,?,?,?)",
            (str(path), int(stamp.timestamp()), role, model),
        )
    db.commit()
    db.close()
    result = astra_usage.snapshot(tmp_path, now=int(stamp.timestamp()) + 2)
    assert (
        result["uncached"] == 30 and result["output"] == 22 and result["requests"] == 1
    )
    assert result["sessions"] == result["delegating"] == result["lookups"] == 1
    assert result["dispatches"] == result["support"] == 1 and result["tool_calls"] == 3
    assert "PRIVATE" not in str(result)


def test_wrappers_and_completed_turns():
    def event(n, kind, **data):
        return json.dumps(
            dict(
                timestamp=f"1970-01-01T00:00:{n:02d}Z", payload=dict(type=kind, **data)
            )
        ).encode()

    def usage(n):
        return event(
            n,
            "token_count",
            info=dict(
                total_token_usage=dict(total_tokens=n),
                last_token_usage=dict(
                    input_tokens=100, cached_input_tokens=90, output_tokens=5
                ),
            ),
        )

    lines = [
        event(1, "task_started"),
        event(
            2, "custom_tool_call", input="await eval(load('delegate'))()", call_id="abc"
        ),
        usage(3),
        event(
            6,
            "custom_tool_call_output",
            call_id="abc",
            output=[
                dict(type="text", text='{"id":"run-12345678","status":"completed"}')
            ],
        ),
        usage(7),
        event(8, "task_complete"),
        event(9, "task_started"),
        usage(10),
    ]
    result = astra_usage.measure(lines, 0, 20, submitted={"run-12345678": 4})
    assert result["requests"] == 3 and result["complete"] == 1
    assert result["turn_tokens"] == result["delegated_tokens"] == 30
    assert result["returned_turns"] == result["dispatches"] == result["indirect"] == 1
    assert result["after_tokens"] == 15 and result["after_requests"] == 1
    assert not astra_usage.measure(lines, 0, 20, submitted={"run-12345678": 0})[
        "dispatches"
    ]


def test_script_lookalikes():
    def ops(s):
        return astra_usage.operations(dict(input=s))[0]

    assert ops("await tools['mcp__dsh__dsh_swarm']({})") == {"swarm"}
    assert ops("await tools.mcp__dsh__dsh_submit({})") == {"submit"}
    assert not ops("text('tools.mcp__dsh__dsh_submit({})')")
    assert not ops(
        "// tools.mcp__dsh__dsh_submit({})\n/* tools.mcp__dsh__dsh_swarm({}) */"
    )
    assert not ops("const code=`tools.mcp__dsh__dsh_submit({})`")
    assert not ops("text('ALL_TOOLS.find(dsh)')")


def test_last_return_costs_exclude_earlier_and_incomplete_segments():
    lines = []

    def event(n, kind, **data):
        lines.append(
            json.dumps(
                dict(
                    timestamp=f"1970-01-01T00:00:{n:02d}Z",
                    payload=dict(type=kind, **data),
                )
            ).encode()
        )

    def usage(n):
        event(
            n,
            "token_count",
            info=dict(
                total_token_usage=dict(total_tokens=n),
                last_token_usage=dict(
                    input_tokens=70000, cached_input_tokens=5000, output_tokens=12
                ),
            ),
        )

    ids = ["run-11111111", "run-22222222", "run-33333333"]
    submitted = dict(zip(ids, [2, 6, 6]))
    event(1, "task_started")
    for n, jobs in [(2, ids[:1]), (6, ids[1:])]:
        event(
            n, "custom_tool_call", call_id=str(n), input="tools.mcp__dsh__dsh_batch({})"
        )
        event(
            n + 1,
            "custom_tool_call_output",
            call_id=str(n),
            output=json.dumps([dict(id=j, status="completed") for j in jobs]),
        )
        usage(n + 2)
        usage(n + 2)
    modes = dict.fromkeys(ids, "text")
    assert not astra_usage.measure(lines, 0, 20, submitted, job_modes=modes)[
        "after_output"
    ]
    event(10, "task_complete")
    for mode in ("text", "edit", None):
        modes[ids[-1]] = mode
        result = astra_usage.measure(lines, 0, 20, submitted, job_modes=modes)
        assert result["after_tokens"] == 65012 and result["after_requests"] == 1
        assert result["after_uncached"] == result["after_cold_uncached"] == 65000
        assert result["after_output"] == 12
        assert result["after_text_turns"] == int(mode == "text")
        assert result["after_text_tokens"] == (65012 if mode == "text" else 0)


def test_exclude_monitor_and_partial_turns(tmp_path):
    import hashlib

    home = tmp_path / "sessions"
    home.mkdir()
    db = sqlite3.connect(tmp_path / "state_5.sqlite")
    db.execute(
        "create table threads (id text,rollout_path text, updated_at int,agent_role text,model text)"
    )
    for name in ("monitor", "worker"):
        path = home / (name + ".jsonl")
        path.write_text(
            json.dumps(
                dict(
                    timestamp="1970-01-01T00:00:10Z",
                    payload=dict(
                        type="token_count",
                        info=dict(
                            last_token_usage=dict(
                                input_tokens=100,
                                cached_input_tokens=90,
                                output_tokens=5,
                            )
                        ),
                    ),
                )
            )
            + "\n"
        )
        db.execute(
            "insert into threads values (?,?,20,NULL,'astra')", (name, str(path))
        )
    db.commit()
    db.close()
    stats = astra_usage.snapshot(
        tmp_path, 20, observer=hashlib.sha256(b"monitor").hexdigest()
    )
    assert stats["sessions"] == 2 and stats["others"]["sessions"] == 1
    assert stats["others"]["complete"] == 0 and "monitor" not in str(stats)


def test_yield_and_wait_keep_original_dispatch():
    def event(n, kind, **data):
        return json.dumps(
            dict(
                timestamp=f"1970-01-01T00:00:{n:02d}Z", payload=dict(type=kind, **data)
            )
        ).encode()

    waiting = "Script running with cell ID g34:810\nWall time 1 seconds"
    lines = [
        event(1, "task_started"),
        event(
            2,
            "custom_tool_call",
            input="await tools.mcp__dsh__dsh_swarm({})",
            call_id="a",
        ),
        event(3, "custom_tool_call_output", call_id="a", output=waiting),
        event(
            4,
            "function_call",
            call_id="b",
            name="wait",
            arguments='{"cell_id":"g34:810","yield_time_ms":1000}',
        ),
        event(5, "function_call_output", call_id="b", output=waiting),
        event(
            6,
            "function_call",
            call_id="c",
            name="wait",
            arguments='{"cell_id":"g34:810","yield_time_ms":120000}',
        ),
        event(
            7,
            "function_call_output",
            call_id="c",
            output=[dict(type="text", text='{"id":"run-12345678","status":"review"}')],
        ),
        event(
            8,
            "token_count",
            info=dict(
                last_token_usage=dict(
                    input_tokens=100, cached_input_tokens=90, output_tokens=7
                )
            ),
        ),
        event(9, "task_complete"),
    ]
    r = astra_usage.measure(lines, 0, 30, submitted={"run-12345678": 2})
    assert (
        r["dispatches"] == r["matched_jobs"] == r["short_waits"] == 1
        and r["waits"] == 2
    )
    assert r["after_tokens"] == 17 and r["returned_turns"] == 1


def test_cold_resume_and_long_request_counters():
    def event(n, kind, **data):
        return json.dumps(
            dict(
                timestamp=f"1970-01-01T00:00:{n:02d}Z", payload=dict(type=kind, **data)
            )
        ).encode()

    def usage(n, total, inp, cached, out):
        return event(
            n,
            "token_count",
            info=dict(
                total_token_usage=dict(total_tokens=total),
                last_token_usage=dict(
                    input_tokens=inp, cached_input_tokens=cached, output_tokens=out
                ),
            ),
        )

    in_turn_cold = usage(14, 3, 180000, 0, 10)
    lines = [
        event(5, "task_complete"),  # before since, still arms a resume
        event(11, "task_started"),
        usage(12, 1, 200000, 1000, 50),  # large cold first request: a resume
        usage(13, 2, 150000, 140000, 20),  # second large event, warm
        in_turn_cold,  # large cold, but not the first request of the turn
        in_turn_cold,  # duplicate report
        usage(16, 4, 2000, 0, 5),  # small cold
    ]
    r = astra_usage.measure(lines, 10, 20)
    assert r["requests"] == 4 and r["uncached"] == 391000
    assert r["cached"] == 141000 and r["output"] == 85
    assert r["long_requests"] == 3
    assert r["cold_requests"] == 2 and r["cold_uncached"] == 379000
    assert r["cold_resumes"] == 1
    s = astra_usage.summary([r])
    assert s["requests"] == 4 and s["uncached"] == 391000 and s["output"] == 85
    assert s["long_requests"] == 3 and s["cold_requests"] == 2
    assert s["cold_uncached"] == 379000 and s["cold_resumes"] == 1


def test_dispatch_outcomes_and_idle_miss():
    def row(t, typ, **kw):
        return json.dumps(
            dict(
                timestamp=datetime.fromtimestamp(t, timezone.utc).isoformat(),
                payload=dict(type=typ, **kw),
            )
        ).encode()

    lines = [
        row(1, "task_complete"),
        row(4000, "task_started"),
        row(
            4001,
            "token_count",
            info=dict(
                last_token_usage=dict(
                    input_tokens=100000, cached_input_tokens=0, output_tokens=30
                )
            ),
        ),
    ]
    for i, out in enumerate(
        ['{"status":"invalid"}', "undefined", '{"id":"run-12345678","status":"review"}']
    ):
        lines.extend(
            [
                row(
                    4002 + i * 2,
                    "custom_tool_call",
                    input="tools.mcp__dsh__dsh_submit({})",
                    call_id=str(i),
                ),
                row(
                    4003 + i * 2, "custom_tool_call_output", call_id=str(i), output=out
                ),
            ]
        )
    lines.extend(
        [
            json.dumps(
                dict(type="compacted", timestamp="1970-01-01T01:06:48Z", payload={})
            ).encode(),
            row(4010, "task_complete"),
        ]
    )
    r = astra_usage.measure(lines, 2000, 5000, {"run-12345678": 4006})
    assert (
        r["dispatches"] == 3
        and r["invalid_dispatches"]
        == r["missing_results"]
        == r["linked_dispatches"]
        == 1
    )
    assert r["idle_resumes"] == r["compactions"] == r["confirmed_turns"] == 1
    assert r["confirmed_tokens"] == 100030 and r["idle_uncached"] == 100000
