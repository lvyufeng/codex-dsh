import json
import pytest

from assignments import validate_members
import teams


def test_key_isolation(tmp_path):
    specs = [
        dict(task="first", name="a", files=["x.py"]),
        dict(task="second", name="b"),
    ]
    members = validate_members(specs)[0]

    def key(name="team", home=tmp_path, model="one", roles=members, context=None):
        return teams.key(name, str(home), model, roles, context, False)

    assert key() == key(roles=members[::-1])
    assert key() == key(roles=[dict(m, task="new goal") for m in members])
    assert (
        len(
            {
                key(),
                key(model="two"),
                key(name="else"),
                key(home=tmp_path.parent),
                key(context=["z.py"]),
                key(roles=[members[1], dict(members[0], files=["y.py"])]),
            }
        )
        == 6
    )
    for bad in ("../a", "a b", "../../bad", ""):
        with pytest.raises(ValueError):
            key(name=bad)


def test_cross_job_lease_reset_and_stale_followup(tmp_path, monkeypatch):
    monkeypatch.setattr(teams, "select_backend", lambda: "acp")

    def job(name, reset=False):
        root = tmp_path / "jobs" / name
        root.mkdir(parents=True)
        (root / "continuity.json").write_text(
            json.dumps(dict(key="scope", names=["writer", None], reset=reset))
        )
        return root

    def finish(root, session):
        (root / "team/1/attempts.json").write_text(
            json.dumps([dict(session=session, backend="acp", code=0)])
        )
        (root / "attempts.json").write_text("[]")
        (root / "answer.json").write_text('{"status":"completed"}')

    first = job("one")
    second = job("two")
    with teams.active(first):
        work = (first / "team/1/work").resolve()
        (work / "old.py").write_text("old")
        with pytest.raises(teams.TeamError, match="busy"):
            with teams.active(second):
                pytest.fail()
        finish(first, "original")
    assert not list(work.iterdir())
    with teams.active(second):
        assert (second / "team/1/work").resolve() == work
        assert json.loads((second / "team/1/resume.json").read_text()) == "original"
        assert not (second / "team/2/resume.json").exists()
        finish(second, "next")
    with pytest.raises(teams.TeamError, match="advanced"):
        with teams.active(first):
            pytest.fail()
    reset = job("three", True)
    with teams.active(reset):
        assert not (reset / "team/1/resume.json").exists()
        finish(reset, "new")
    failed = job("four")
    with teams.active(failed):
        assert (failed / "team/1/resume.json").exists()
    fresh = job("five")
    with teams.active(fresh):
        assert not (fresh / "team/1/resume.json").exists()
