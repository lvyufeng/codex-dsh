"""Exercise the installed stdio server without invoking a live model."""

import asyncio
import json
import os
from pathlib import Path
import subprocess
import tempfile
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def exercise(env, live):
    config = json.loads(
        subprocess.check_output(["codex", "mcp", "get", "dsh", "--json"])
    )["transport"]
    params = StdioServerParameters(
        command=config["command"], args=config["args"], env=env
    )
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        tools = await s.list_tools()
        assert {t.name for t in tools.tools} == {
            "dsh_submit",
            "dsh_dashboard",
            "dsh_swarm",
            "dsh_batch",
            "dsh_result",
            "dsh_evidence",
            "dsh_followup",
            "dsh_cancel",
        }

        async def call(name, **args):
            result = await s.call_tool("dsh_" + name, args)
            assert not result.is_error, result.content
            return json.loads(result.content[0].text)

        if live:
            print("User-level MCP tool discovery passed")
            return
        repo = Path(env["HOME"]) / "first project"
        other = Path(env["HOME"]) / "second"
        for args in [
            dict(task="bad", model="other"),
            dict(
                task="bad",
                workspace=str(repo),
                files=["../escape.py"],
                test="tests/test_x.py",
            ),
            dict(task="bad", files=["foo.py"]),
            dict(task="bad", workspace=str(repo), files=[".env"]),
            dict(task="bad", workspace=str(repo), files=["foo.py"], context=["foo.py"]),
        ]:
            assert (await s.call_tool("dsh_submit", args)).is_error
        cancel_id = (await call("submit", task="slow", wait_seconds=0))["id"]
        assert (await call("cancel", job=cancel_id))[
            "status"
        ] == "cancellation requested"
        assert (await call("result", job=cancel_id, wait_seconds=10))[
            "status"
        ] == "cancelled"
        packet = await call("submit", task="question", wait_seconds=10)
        assert packet["status"] == "completed" and packet["answer"] == "ok"
        job = packet["id"]
        for turn in range(1, 4):
            if turn > 1:
                await call("followup", job=job, task="continue")
            result = await call("result", job=job, wait_seconds=10)
            assert result["status"] == "completed" and "tokens" not in result
            state = Path(env["HOME"]) / ".local/state/codex-dsh/jobs" / job
            saved = json.loads((state / "answer.json").read_text())
            assert (
                saved["backend"] == env.get("EXPECTED_BACKEND", "dsh-headless-mcp")
                and saved["tokens"] == turn * 42
            )
        swarm = await call(
            "swarm",
            task="two opinions",
            members=[dict(task="first"), dict(task="second", stage=2)],
        )
        assert swarm["answer"] == "1 ok | 2 ok"
        follow = await call("followup", job=swarm["id"], task="continue")
        assert follow["status"] == "completed" and follow["answer"] == swarm["answer"]
        group = await call(
            "batch",
            items=[
                dict(task="question"),
                dict(
                    task="inspect",
                    workspace=str(other),
                    mode="inspect",
                    files=["foo.py"],
                ),
            ],
        )
        assert [v["answer"] for v in group] == ["ok", "x=7"]
        assert (
            await s.call_tool("dsh_followup", dict(job=job, task="continue"))
        ).is_error
        job = (
            await call(
                "submit",
                task="repair",
                workspace=str(repo),
                base="HEAD",
                files=["foo.py"],
                test="tests/test_x.py",
                model="minimax-m4",
            )
        )["id"]
        result = await call("result", job=job, wait_seconds=15)
        assert result["status"] == "review" and result["tests"] == "0->1/1", result
        assert "+x=2" in str(await call("evidence", job=job, source="patch"))
        assert "diff" in result and "tokens" not in result
        revised = await call("followup", job=job, task="continue with same behavior")
        assert revised["status"] == "review" and revised["diff"] == result["diff"]
        assert (repo / "foo.py").read_text() == "x=100\n"
        assert "assert foo.x" in str(
            await call("evidence", job=job, source="test", match="assert foo.x")
        )
        inspect = (
            await call(
                "submit",
                task="inspect",
                mode="inspect",
                workspace=str(other),
                files=["foo.py"],
            )
        )["id"]
        inspected = await call("result", job=inspect, wait_seconds=10)
        grouped = await call("result", job=[job, inspect], wait_seconds=10)
        assert [j["id"] for j in grouped] == [job, inspect]
        assert inspected["answer"] == "x=7", inspected
        await call("followup", job=inspect, task="continue inspect")
        assert (await call("result", job=inspect, wait_seconds=10))["answer"] == "x=7"
        edit = (
            await call(
                "submit",
                task="update",
                workspace=str(other),
                files=["foo.py"],
                create=["demo.ts"],
            )
        )["id"]
        out = await call("result", job=edit, wait_seconds=10)
        assert out["status"] == "unverified" and out["parsed"] == "1/2", out
        diff = await call("evidence", job=edit, source="patch")
        assert "-x=7" in str(diff) and "demo.ts" in str(diff)
        assert (
            not (other / "demo.ts").exists()
            and (other / "foo.py").read_text() == "x=7\n"
        )
        assert "+x=2" in str(await call("evidence", job=job, source="patch"))
        print(
            "Offline text, resume, cancellation, Git repair, non-Git inspect and edit passed",
            env.get("EXPECTED_BACKEND", "headless"),
        )


def sandbox(home):
    (home / ".local/bin").mkdir(parents=True)
    app = Path(__file__).resolve().parents[1] / "plugins/dsh"
    (home / ".local/bin/codex-dsh").symlink_to(app / "launcher.sh")
    (home / ".config/codex-dsh").mkdir(parents=True)
    import sys

    (home / ".config/codex-dsh/mcp-python").write_text(sys.executable)
    (home / ".config/codex-dsh/plugin-root").write_text(str(app))
    (home / ".config/codex-dsh/tool-dirs").write_text(str(home) + "\n")
    worker = Path.home() / ".config/codex-dsh/worker-python"
    (home / ".config/codex-dsh/worker-python").write_text(worker.read_text())
    repo = home / "first project"
    other = home / "second"
    other.mkdir()
    (other / "foo.py").write_text("x=7\n")
    (repo / "tests").mkdir(parents=True)
    (repo / "foo.py").write_text("x=1\n")
    (repo / "tests/test_x.py").write_text(
        "def test_x():\n    import foo\n    assert foo.x == 2\n"
    )
    for args in [
        ["init", "-q"],
        ["add", "."],
        [
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "test: isolated DSH smoke fixture",
        ],
    ]:
        subprocess.run(["git", *args], cwd=repo, check=True)
    (repo / "foo.py").write_text("x=100\n")
    user_site = Path(
        subprocess.check_output(
            [
                worker.read_text().strip(),
                "-B",
                "-c",
                "import site;print(site.getusersitepackages())",
            ],
            text=True,
        ).strip()
    )
    if user_site.is_dir() and user_site.is_relative_to(Path.home()):
        target = home / user_site.relative_to(Path.home())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(user_site)
    web = home / ".dsh/profiles/web"
    web.mkdir(parents=True)
    provider = dict(
        displayName="Fake",
        api="mock",
        baseURL="https://example.invalid",
        apiKeyEnv="OCTOPUS_API_KEY",
        defaultContextWindow=10000,
        models=[
            dict(id=m, reasoningEfforts={"max": "max"})
            for m in ("deepseek-v4.1-flash", "minimax-m4")
        ],
    )
    (web / "cordis.patch.yml").write_text(
        json.dumps([dict(config=dict(providers=dict(octopus=provider)))])
    )
    fake = home / "dsh"
    fake.write_text("""#!/usr/bin/python3 -B
import json,sys,pathlib
task=sys.stdin.read()
if "slow" in task:
    import time
    time.sleep(20)
if "continue" in task: assert "fixture" in sys.argv
answer="ok"
if "inspect" in task:
    assert sys.argv[sys.argv.index("--permission-mode")+1]=="read-only"
    answer=pathlib.Path("foo.py").read_text().strip()
elif pathlib.Path("foo.py").is_file():
    pathlib.Path("foo.py").write_text("x=2\\n")
    if "demo.ts" in task: pathlib.Path("demo.ts").write_text("export const x=2;\\n")
print(json.dumps(dict(type="status",phase="step_end",usage=dict(totalTokens=42))))
print(json.dumps(dict(type="final",sessionId="fixture",reason=dict(kind="completed"),text=answer)))
""")
    fake.chmod(0o700)
    return dict(
        HOME=str(home),
        PATH=str(home) + ":" + os.environ["PATH"],
        PYTHONDONTWRITEBYTECODE="1",
    )


if __name__ == "__main__":
    asyncio.run(exercise(dict(HOME=str(Path.home()), PATH=os.environ["PATH"]), True))
    with tempfile.TemporaryDirectory() as td:
        env = sandbox(Path(td))
        asyncio.run(exercise(env, False))
        env.update(CODEX_DSH_BACKEND="direct", EXPECTED_BACKEND="direct")
        asyncio.run(exercise(env, False))
