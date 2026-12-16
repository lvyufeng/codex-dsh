"""Exercise dependency scheduling and peer questions without model calls."""

from threading import Event

from assignments import validate_members
from swarm import execute


def reply(child, summary):
    return dict(reason="completed", code=0, summary=summary, session=child.name)


def run(tmp_path, specs, worker):
    (tmp_path / "work").mkdir()
    members, _, _ = validate_members(specs)
    return execute(tmp_path, "test", "goal", members, worker)


def test_dependent_runs_while_peer_waits(tmp_path):
    c_done, b_started = Event(), Event()

    def worker(child, model, prompt, session):
        if child.name == "1":
            return reply(child, "A_RESULT")
        if child.name == "2":
            b_started.set()
            assert c_done.wait(4), "c did not run while b waited"
            return reply(child, "B_RESULT")
        assert b_started.wait(4), "b never started"
        assert "A_RESULT" in prompt and "B_RESULT" not in prompt
        c_done.set()
        return reply(child, "C_RESULT")

    specs = [
        dict(task="first", name="a"),
        dict(task="wait", name="b"),
        dict(task="third", name="c", after=["a"]),
    ]
    assert run(tmp_path, specs, worker)["code"] == 0


def test_question_resumes_peer_then_asker(tmp_path):
    runs = {"1": 0, "2": 0}

    def worker(child, model, prompt, session):
        runs[child.name] += 1
        if child.name == "1":
            if session is None:
                return reply(child, "ASK b | required format?")
            assert "snake case" in prompt
            return reply(child, "resolved")
        if session is None:
            return reply(child, "ready")
        assert "required format" in prompt
        return reply(child, "ANSWER snake case")

    specs = [
        dict(task="ask the peer", name="a"),
        dict(task="answer the peer", name="b"),
    ]
    result = run(tmp_path, specs, worker)
    assert runs == {"1": 2, "2": 2}
    assert result["code"] == 0
    assert "resolved" in result["summary"]
    assert "required format" not in result["summary"]


def test_mutual_questions_are_cycle(tmp_path):
    runs = {}

    def worker(child, model, prompt, session):
        runs[child.name] = runs.get(child.name, 0) + 1
        if runs[child.name] > 2:
            return reply(child, "resolved")
        other = "b" if child.name == "1" else "a"
        return reply(child, f"ASK {other} | ping?")

    specs = [dict(task="ask b", name="a"), dict(task="ask a", name="b")]
    result = run(tmp_path, specs, worker)
    assert result["code"] != 0
    assert "cycle" in result["reason"].lower()


def test_counterproposal_without_supervisor_round_trip(tmp_path):
    specs = [dict(task="agree", name="a"), dict(task="check", name="b")]

    def worker(child, model, prompt, session):
        if child.name == "1":
            if not session:
                return reply(child, "PROPOSE b | encode in hex")
            assert "COUNTER decimal" in prompt
            return reply(child, "AGREED: decimal")
        if not session:
            return reply(child, "ready")
        assert "encode in hex" in prompt
        return reply(child, "COUNTER: decimal")

    result = run(tmp_path, specs, worker)
    assert result["code"] == 0 and result["metrics"]["exchanges"] == 1
    assert (
        "AGREED: decimal" in result["summary"]
        and "encode in hex" not in result["summary"]
    )


def test_unchanged_peer_required_for_negotiation(tmp_path):
    specs = [
        dict(task="agree", name="a"),
        dict(task="create", name="b", create=["tool.py"]),
    ]

    def worker(child, model, prompt, session):
        if child.name == "1":
            return reply(child, "PROPOSE b | use decimal")
        (child / "work/tool.py").write_text("x=2" if session else "x=1")
        return reply(child, "ACCEPT decimal" if session else "ready")

    result = run(tmp_path, specs, worker)
    assert result["code"] and "scope violation" in result["reason"]
    assert not (tmp_path / "work/tool.py").exists()


def test_review_retry_recomputes_dependents_only(tmp_path):
    import json

    specs = [
        dict(name="a", task="write a", create=["a.py"]),
        dict(name="b", task="read a", after=["a"], create=["b.py"]),
        dict(name="c", task="independent", create=["c.py"]),
        dict(task="review", stage=2),
    ]
    members = validate_members(specs)[0]
    (tmp_path / "work").mkdir()
    counts = [0] * 5

    def worker(child, model, prompt, session):
        i = int(child.name)
        counts[i] += 1
        if i == 4:
            return reply(child, "PASS" if session else "FIX a.py | wrong value")
        if i == 2:
            assert (child / "work/a.py").read_text() == str(counts[1])
        (child / "work" / f"{'abc'[i - 1]}.py").write_text(str(counts[i]))
        return reply(child, "written")

    first = execute(tmp_path, "test", "goal", members, worker, blind_review=True)
    (tmp_path / "attempts.json").write_text(json.dumps([first]))
    second = execute(
        tmp_path,
        "test",
        "goal",
        members,
        worker,
        blind_review=True,
        retry_file=first["fix"],
    )
    assert second["review"] == "PASS" and counts[1:] == [2, 2, 1, 2]


def test_mixed_routes_and_review(tmp_path):
    import pytest

    with pytest.raises(ValueError):
        validate_members([dict(task="a", model="other"), dict(task="b")])
    members = validate_members(
        [
            dict(task="write", create=["x.py"], model="minimax-m4"),
            dict(task="check", stage=2, model="deepseek-v4.1-flash"),
        ]
    )[0]
    (tmp_path / "work").mkdir()

    def worker(child, model, prompt, session):
        if child.name == "1":
            assert model == "minimax-m4"
            (child / "work/x.py").write_text("x=1")
            return reply(child, "ok")
        assert model == "deepseek-v4.1-flash"
        return reply(child, "PASS")

    assert (
        execute(
            tmp_path, "deepseek-v4.1-flash", "goal", members, worker, blind_review=True
        )["review"]
        == "PASS"
    )
