"""Document handoffs are local, bounded and only for the initial text result."""

import asyncio
import json

import pytest

import controller
import job


@pytest.mark.parametrize(
    "task, hint",
    [
        ("Review LaTeX layout", True),
        ("检查技术报告排版", True),
        ("Plan main.tex", True),
        ("pytest context and text processing", False),
        ("report an error", False),
    ],
)
def test_document_hint(tmp_path, monkeypatch, task, hint):
    def worker(*args):
        return dict(code=0, reason="completed", summary="ok", session="s", usage={})

    monkeypatch.setattr(job.run, "worker", worker)
    monkeypatch.setattr(controller, "resolve", lambda _: tmp_path)

    def result(**extra):
        job.execute_request(tmp_path, dict(task=task, **extra), job.run.MODELS[0])
        return json.loads(asyncio.run(controller.dsh_result("job")))

    packet = result()
    assert packet["answer"] == "ok" and ("handoff" in packet) is hint
    if hint:
        assert packet["handoff"] == job.HANDOFF and task not in job.HANDOFF
    assert "handoff" not in result()
    (tmp_path / "text-state.json").unlink()
    assert "handoff" not in result(
        case=dict(mode="inspect", files=["a.tex"], context=[])
    )
