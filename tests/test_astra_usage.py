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
