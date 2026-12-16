import json
import pytest
import controller
import swarm
from assignments import validate_members
from recovery import finish_turn, rounds


def test_only_truncated_member_resumes(tmp_path):
    (tmp_path / "work").mkdir()
    members = validate_members(
        [dict(task="write", create=["x.py"]), dict(task="independent")]
    )[0]
    calls = []

    def worker(child, model, prompt, session):
        calls.append((child.name, session))
        if child.name == "1":
            path = child / "work/x.py"
            if session is None:
                path.write_text("x=")
                return dict(code=1, reason="max-tokens", session="abc", cleanup=True)
            assert path.read_text() == "x=" and session == "abc"
            path.write_text("x=1")
        return dict(
            code=0, session=session or "other", reason="completed", summary="done"
        )

    result = swarm.execute(tmp_path, "test", "complete", members, worker)
    assert result["code"] == 0 and rounds([result]) == 2
    assert sorted(calls, key=str) == sorted(
        [("1", None), ("2", None), ("1", "abc")], key=str
    )
    assert (tmp_path / "work/x.py").read_text() == "x=1"
    assert json.loads((tmp_path / "team/1/attempts.json").read_text())[0]["continued"]


@pytest.mark.parametrize(
    "event",
    [
        dict(reason="timeout"),
        dict(reason="cancelled"),
        dict(cleanup=False),
        dict(session=None),
        dict(session="wrong"),
    ],
)
def test_never_replay_unknown(tmp_path, event):
    calls = []

    def worker(*args):
        calls.append(1)
        return dict(
            dict(code=1, reason="max-tokens", cleanup=True, session="abc"), **event
        )

    finish_turn(tmp_path, "m", "go", "abc", worker, allow=True)
    assert len(calls) == 1


def test_review_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(controller.teams, "select_backend", lambda: "acp")
    args = dict(task="doc", workspace=str(tmp_path), create=["file.md"])
    req, _ = controller.prepare_request(**args)
    controller.add_review(req)
    controller.add_review(req)
    assert len(req["case"]["members"]) == 2 and req["case"]["blind_review"]
    req, _ = controller.prepare_request(**args, mode="edit")
    controller.add_review(req)
    assert "members" not in req["case"]


def test_repeated_cutoff_stops_without_partial_result(tmp_path):
    seen = []

    def worker(*args):
        seen.append(args[-1])
        return dict(code=1, session="abc", reason="max-tokens", summary="unfinished")

    result = finish_turn(tmp_path, "test", "issue", None, worker, allow=True)
    assert result["code"] and not result["summary"] and seen == [None, "abc"]


def test_provider_diagnostics_use_only_safe_categories():
    from acp_worker import rpc_failure

    for text, label in (
        ("HTTP 429 user info", "rate-limit"),
        ("unknown input", "failed"),
        ("unknown max_tokens", "output-limit"),
    ):
        result = rpc_failure("session/prompt", dict(message=text))
        assert text not in result and label in result
