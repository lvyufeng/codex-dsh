"""Offline integration tests exercise the Node lifecycle and Python fallback."""

import json
import threading

import pytest

import executor


@pytest.fixture(params=["headless", "direct"])
def worker(request, tmp_path, monkeypatch):
    (tmp_path / "work").mkdir()
    exe = tmp_path / "dsh"
    exe.write_text("""#!/usr/bin/python3 -B
import json,sys,time
from pathlib import Path
args=sys.argv
assert args[args.index("--approval-policy")+1]=="never"
assert args[args.index("--permission-mode")+1]=="read-only"
task=sys.stdin.read()
Path("../called").open("a").write("dispatch\\n")
if task=="hang": time.sleep(30)
print(json.dumps(dict(type="status",phase="step_end",usage={} if task=="unknown" else dict(totalTokens=71))),flush=True)
if task in ("budget","cancel"): time.sleep(30)
print(json.dumps(dict(type="final",sessionId="abc",reason=dict(kind="completed"),text="ok")))
""")
    exe.chmod(0o700)
    monkeypatch.setenv("CODEX_DSH_BACKEND", request.param)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/local/bin:/usr/bin:/bin")

    def invoke(task, session=None):
        return executor.dispatch(
            tmp_path, "deepseek-v4.1-flash", task, session, "fixture.yml"
        )

    return invoke


def test_accounting(worker, tmp_path):
    row = worker("input-not-for-ledger")
    assert row["code"] == 0 and row["usage"]["totalTokens"] == 71
    assert row["session"] == "abc" and not row["partial"]
    if row["backend"] == "dsh-headless-mcp":
        ledger = (tmp_path / "ledger.jsonl").read_text()
        assert "input-not-for-ledger" not in ledger
        record = json.loads(ledger)
        assert (
            record["usage"] == row["usage"] and record["server"]["version"] == "0.2.7"
        )
        assert not list(tmp_path.rglob("stdout.jsonl"))


def test_partial(worker):
    assert worker("unknown")["partial"]


def test_remaining_budget(worker, tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "BUDGET", 100000)
    (tmp_path / "attempts.json").write_text('[{"usage":{"totalTokens":99950}}]')
    row = worker("budget")
    assert row["reason"] == "budget" and row["partial"] and row["code"] != 0


def test_session_mismatch(worker):
    row = worker("input", "other")
    assert row["reason"] == "session-mismatch" and row["code"] != 0


def test_cancel(worker, tmp_path):
    timer = threading.Timer(0.6, (tmp_path / "cancel").touch)
    timer.start()
    try:
        row = worker("cancel")
    finally:
        timer.cancel()
    assert row["reason"] == "cancelled" and row["code"] != 0


def test_timeout_does_not_replay(worker, tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "TIMEOUT", 1)
    row = worker("hang")
    assert row["reason"] == "timeout" and row["code"] == 124
    assert (tmp_path / "called").read_text() == "dispatch\n"


def test_missing_adapter(worker, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(executor, "ADAPTER", tmp_path / "missing")
    monkeypatch.setenv("CODEX_DSH_BACKEND", "auto")
    assert worker("input")["backend"] == "direct"
    monkeypatch.setenv("CODEX_DSH_BACKEND", "headless")
    with pytest.raises(RuntimeError):
        worker("input")
    assert (tmp_path / "called").read_text() == "dispatch\n"


def test_unlimited_by_default(worker, tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "BUDGET", 0)
    (tmp_path / "attempts.json").write_text('[{"usage":{"totalTokens":150000}}]')
    assert worker("continue")["code"] == 0


def test_idle_expiry_precedes_hard_cap(worker, monkeypatch):
    monkeypatch.setattr(executor, "TIMEOUT", 8)
    monkeypatch.setattr(executor, "IDLE_TIMEOUT", 1)
    row = worker("hang")
    assert row["reason"] == "timeout" and row["code"] == 124
    assert row["seconds"] < 7
