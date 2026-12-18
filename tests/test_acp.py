"""ACP wire tests use a local stdio fixture and never run a model."""

import json

import pytest

import executor


@pytest.fixture
def invoke(tmp_path, monkeypatch):
    (tmp_path / "work").mkdir()
    profile = tmp_path / ".dsh/profiles/acp/cordis.yml"
    profile.parent.mkdir(parents=True)
    profile.touch()
    cli = tmp_path / "dsh"
    cli.write_text(r"""#!/usr/bin/python3 -B
import json,sys
from pathlib import Path
assert sys.argv[1:3]==["acp","--patch"]
model=json.loads(Path(sys.argv[3]).read_text())[-1]["config"]["model"]
def send(**msg):
    print(json.dumps(dict(jsonrpc="2.0",**msg)),flush=True)
def update(sid,kind,text,mid):
    send(method="session/update",params=dict(sessionId=sid,update=dict(
        sessionUpdate=kind,messageId=mid,content=dict(type="text",text=text))))
for line in sys.stdin:
    req=json.loads(line)
    method=req["method"]
    args=req["params"]
    with Path("../calls").open("a") as out:
        print(method,file=out)
    if method=="initialize":
        result=dict(protocolVersion=1,agentCapabilities=dict(sessionCapabilities=dict(resume={},close={})))
    elif method in ("session/new","session/resume","session/set_config_option"):
        if method=="session/set_config_option":
            assert args["configId"]=="reasoning_effort" and args["value"]=="max"
        else:
            assert args["cwd"]==str(Path.cwd()) and args["mcpServers"]==[]
        if method=="session/resume":
            assert args["sessionId"]=="saved"
        route="other" if Path("../wrong").exists() else "octopus"
        result=dict(configOptions=[dict(id="model",currentValue=json.dumps([route,model]))])
        effective="max" if method=="session/set_config_option" and not Path("../downgrade").exists() else "medium"
        choices=[] if Path("../unsupported").exists() else [dict(value="max")]
        result["configOptions"].append(dict(id="reasoning_effort",currentValue=effective,options=choices))
        if method=="session/new":
            result["sessionId"]="saved"
    elif method=="session/prompt":
        assert args["sessionId"]=="saved"
        task=args["prompt"][0]["text"]
        if task=="ticks":
            import time
            for i in range(8):
                time.sleep(.1)
                update("saved","agent_thought_chunk","hidden","t")
        if task in ("hang","idle","ticks") and not (task=="ticks" and not Path("../hard").exists()):

            cancel=json.loads(sys.stdin.readline())
            assert cancel["method"]=="session/cancel"
            Path("../cancelled").touch()
            if task=="hang": break
            send(id=req["id"],result=dict(stopReason="cancelled"))
            continue
        send(id=77,method="session/request_permission",params={})
        assert json.loads(sys.stdin.readline())["result"]["outcome"]["outcome"]=="cancelled"
        update("saved","agent_message_chunk","old","a")
        update("saved","agent_message_chunk","O","b")
        update("saved","agent_thought_chunk","ignored","b")
        update("another","agent_message_chunk","ignored","b")
        update("saved","agent_message_chunk","K","b")
        result=dict(stopReason="end_turn")
    else:
        assert method=="session/close"
        result={}
    send(id=req["id"],result=result)
""")
    cli.chmod(0o700)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("CODEX_DSH_BACKEND", "auto")
    monkeypatch.setattr(executor, "BUDGET", 0)

    def call(task="test", session=None):
        patch = tmp_path / "patch.yml"
        patch.write_text("[]")
        return executor.dispatch(tmp_path, "minimax-m4", task, session, str(patch))

    return call


def test_new_and_resume(invoke, tmp_path):
    for session in [None, "saved"]:
        row = invoke(session=session)
        assert row["code"] == 0 and row["backend"] == "acp"
        assert row["summary"] == "OK" and row["session"] == "saved"
        assert row["partial"] and row["cleanup"]
        (tmp_path / "attempts.json").write_text(json.dumps([row]))
    assert (tmp_path / "calls").read_text().splitlines() == [
        "initialize",
        "session/new",
        "session/set_config_option",
        "session/prompt",
        "session/close",
        "initialize",
        "session/resume",
        "session/set_config_option",
        "session/prompt",
        "session/close",
    ]


def test_wrong_route_stops_before_prompt(invoke, tmp_path):
    (tmp_path / "wrong").touch()
    row = invoke()
    assert row["reason"] == "route-mismatch" and row["code"]
    assert "session/prompt" not in (tmp_path / "calls").read_text()


def test_timeout_sends_cancel(invoke, tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "TIMEOUT", 1)
    row = invoke("hang")
    assert row["code"] == 124 and row["reason"] == "timeout" and row["cleanup"]
    assert not row["safe_resume"]
    assert (tmp_path / "cancelled").exists()
    assert (tmp_path / "calls").read_text().count("session/prompt") == 1


def test_explicit_budget(invoke, monkeypatch):
    monkeypatch.setenv("CODEX_DSH_BACKEND", "acp")
    monkeypatch.setattr(executor, "BUDGET", 1000)
    with pytest.raises(ValueError, match="budget"):
        invoke()


def test_pool_transport_reuse_and_retirement(invoke, tmp_path):
    import asyncio
    from acp_worker import Pool

    patch = tmp_path / "config.yml"
    patch.write_text('[{"config":{"model":"minimax-m4"}}]')
    req = dict(
        cli=str(tmp_path / "dsh"),
        model="minimax-m4",
        patch=str(patch),
        textOnly=True,
        session=None,
        timeout=4,
        task="one",
    )

    async def exercise():
        pool = Pool(size=1, ttl=0.25)
        try:
            a = await pool.dispatch(tmp_path, req)
            b = await pool.dispatch(tmp_path, dict(req, session=a["session"]))
            assert (
                not a["pool_hit"]
                and b["pool_hit"]
                and b["resumed"]
                and b["summary"] == "OK"
            )
            assert (tmp_path / "calls").read_text().count("initialize") == 1
            first = next(iter(pool.idle))
            c = await pool.dispatch(tmp_path, dict(req, textOnly=False))
            assert not c["pool_hit"] and first.process.returncode is not None
            other = next(iter(pool.idle))
            await asyncio.sleep(0.4)
            assert not pool.idle and other.process.returncode is not None
        finally:
            await pool.shutdown()

    asyncio.run(exercise())


def test_pool_cancels_waiter_without_replay(invoke, tmp_path):
    import asyncio
    from acp_worker import Pool

    async def exercise():
        pool = Pool(size=1)
        await pool.capacity.acquire()
        task = asyncio.create_task(
            pool.dispatch(tmp_path, dict(timeout=3, model="minimax-m4"))
        )
        await asyncio.sleep(0.04)
        (tmp_path / "cancel").touch()
        assert (await task)["reason"] == "cancelled"
        assert not (tmp_path / "calls").exists()

    asyncio.run(exercise())


def test_mcp_pool_across_detached_workers(invoke, tmp_path):
    import asyncio
    import os
    import sys
    from pathlib import Path
    import pool_bridge

    patch = tmp_path / "config.yml"
    patch.write_text('[{"config":{"model":"minimax-m4"}}]')
    request = dict(
        cli=str(tmp_path / "dsh"),
        model="minimax-m4",
        patch=str(patch),
        textOnly=True,
        session=None,
        timeout=4,
        task="one",
    )

    async def job():
        script = """import sys,json
from pathlib import Path
from acp_worker import dispatch_acp
print(json.dumps(dispatch_acp(Path(sys.argv[1]),json.loads(sys.argv[2]))))"""
        with pool_bridge.attach(1) as options:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-B",
                "-c",
                script,
                str(tmp_path),
                json.dumps(request),
                cwd=Path(__file__).resolve().parents[1] / "plugins/dsh",
                stdout=asyncio.subprocess.PIPE,
                **options,
            )
        out, _ = await process.communicate()
        assert process.returncode == 0
        return json.loads(out)

    async def exercise():
        async with pool_bridge.lifespan(None):
            assert not (await job())["pool_hit"]
            assert (await job())["pool_hit"]
            client = next(iter(pool_bridge.pool.idle))
        assert client.process.returncode is not None
        assert "DSH_POOL_FDS" not in os.environ

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ("marker", "reason"),
    [("unsupported", "max-unavailable"), ("downgrade", "max-not-applied")],
)
def test_no_silent_downgrade(invoke, tmp_path, marker, reason):
    (tmp_path / marker).touch()
    row = invoke()
    assert row["code"] and row["reason"] == reason
    assert "session/prompt" not in (tmp_path / "calls").read_text()


@pytest.mark.parametrize("model", ["minimax-m4", "deepseek-v4.1-flash"])
def test_profile_requires_actual_max_mapping(model, tmp_path, monkeypatch):
    import run
    from reasoning import UnsupportedEffort

    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / ".dsh/profiles/web/cordis.patch.yml"
    path.parent.mkdir(parents=True)

    def write(mapping):
        provider = dict(
            apiKeyEnv="OCTOPUS_API_KEY",
            displayName="test",
            api="mock",
            baseURL="https://example.invalid",
            defaultContextWindow=10000,
            models=[dict(id=model, reasoningEfforts=mapping)],
        )
        path.write_text(
            json.dumps([dict(config=dict(providers=dict(octopus=provider)))])
        )

    write({"max": "high"})
    with pytest.raises(UnsupportedEffort):
        run.overlay(model, 8192)
    write({"max": "max"})
    assert run.overlay(model, 8192)[2]["config"]["reasoningEffort"] == "max"


@pytest.mark.parametrize("model", ["minimax-m4", "deepseek-v4.1-flash"])
def test_output_limit_at_both_layers(tmp_path, monkeypatch, model):
    import run

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CODEX_DSH_MAX_OUTPUT_TOKENS", raising=False)
    path = tmp_path / ".dsh/profiles/web/cordis.patch.yml"
    path.parent.mkdir(parents=True)
    spec = dict(id=model, reasoningEfforts={"max": "max"})

    def check(expected):
        route = dict(
            displayName="test",
            api="mock",
            apiKeyEnv="OCTOPUS_API_KEY",
            baseURL="https://example.invalid",
            models=[spec],
            defaultMaxTokens=96000,
            defaultContextWindow=500000,
        )
        path.write_text(json.dumps([dict(config=dict(providers=dict(octopus=route)))]))
        profile = run.overlay(model)
        out = profile[1]["config"]["providers"]["octopus"]
        assert out["defaultMaxTokens"] == out["models"][0]["maxTokens"] == expected
        assert profile[2]["config"]["reasoningEffort"] == "max"

    check(96000)
    monkeypatch.setenv("CODEX_DSH_MAX_OUTPUT_TOKENS", "32000")
    check(32000)
    spec.update(maxTokens=16000)
    check(16000)


def test_idle_timeout_resumes_max_on_fresh_connection(invoke, tmp_path, monkeypatch):
    from recovery import finish_turn

    monkeypatch.setattr(executor, "IDLE_TIMEOUT", 0.45)

    def worker(root, model, prompt, session):
        return invoke(prompt, session)

    row = finish_turn(tmp_path, "minimax-m4", "idle", None, worker, allow=True)
    assert (
        row["recovered_timeout"] == "idle"
        and row["summary"] == "OK"
        and row["effort"] == "max"
    )
    calls = (tmp_path / "calls").read_text().splitlines()
    assert calls.count("session/resume") == 1 and calls.count("initialize") == 2
    assert calls.count("session/set_config_option") == 2


def test_activity_resets_only_idle(invoke, tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "IDLE_TIMEOUT", 0.45)
    assert invoke("ticks")["summary"] == "OK"
    monkeypatch.setattr(executor, "TIMEOUT", 0.65)
    (tmp_path / "hard").touch()
    row = invoke("ticks")
    assert row["timeout_kind"] == "hard" and row["code"] == 124


def test_queue_deadline_is_independent(invoke, tmp_path):
    import asyncio
    from acp_worker import Pool

    patch = tmp_path / "config.yml"
    patch.write_text('[{"config":{"model":"minimax-m4"}}]')
    req = dict(
        cli=str(tmp_path / "dsh"),
        model="minimax-m4",
        patch=str(patch),
        textOnly=True,
        session=None,
        timeout=0.4,
        task="ok",
    )

    async def exercise():
        pool = Pool(size=1, ttl=0)
        await pool.capacity.acquire()
        failed = await pool.dispatch(tmp_path, dict(req, queue_timeout=0.05))
        assert failed["reason"] == "queue-timeout" and not (tmp_path / "calls").exists()
        asyncio.get_running_loop().call_later(0.5, pool.capacity.release)
        row = await pool.dispatch(tmp_path, req)
        assert row["queue_seconds"] >= 0.4 and row["summary"] == "OK"

    asyncio.run(exercise())
