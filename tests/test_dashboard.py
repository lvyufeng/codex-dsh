import json
import dashboard


def save(root, name, obj):
    (root / name).write_text(json.dumps(obj))


def test_minimal_dashboard_and_privacy(tmp_path):
    jobs = tmp_path / "jobs"
    root = jobs / "run-abcdefgh"
    root.mkdir(parents=True)
    save(
        root,
        "task.json",
        dict(
            issue="SENSITIVE",
            workspace="/a/private/base/sample",
            mode="repair",
            members=[dict(name="one"), dict(name="two")],
        ),
    )
    save(
        root,
        "attempts.json",
        [
            dict(
                summary="SENSITIVE",
                session="LEAK",
                metrics=dict(exchanges=1, resumed=2, pool_hits=3),
                dependencies={"2": [1]},
            )
        ],
    )
    save(root, "summary.json", dict(status="review", expected=2, passed=2))
    save(root, "answer.json", dict(status="completed", answer="SENSITIVE"))
    (root / "pending").touch()
    rows = dashboard.collect(jobs)
    assert rows[0]["status"] == "running" and rows[0]["followups"] is None
    assert rows[0]["members"][1]["parents"] == [1]
    html = dashboard.render(rows)
    assert "run-abcdefgh" in html and not any(
        s in html for s in ["LEAK", "SENSITIVE", "/a/private/base", "__BOARD_DATA__"]
    )
    assert "</script><i>" not in dashboard.render([dict(project="</script><i>")])
    (root / "pending").unlink()
    (root / "answer.json").unlink()
    dashboard.event(root, "submit")
    dashboard.event(root, "followup")
    dashboard.event(root, "evidence")
    r = dashboard.collect(jobs)[0]
    assert (
        r["followups"],
        r["evidence"],
        r["resumed"],
        r["exchanges"],
        r["retries"],
    ) == (1, 1, 2, 1, 0)
    assert (tmp_path / "dashboard.html").stat().st_mode & 0o077 == 0


def test_old_or_partial_status(tmp_path):
    root = tmp_path / "run-abcdefgh"
    root.mkdir()
    (root / "attempts.json").write_text("[")
    save(root, "error.json", dict(status="failed", error="not public"))
    assert dashboard.collect(tmp_path)[0]["status"] == "failed"
    save(root, "attempts.json", [dict(requested_effort="max")])
    assert dashboard.collect(tmp_path)[0]["effort"] == "configured"
    save(root, "attempts.json", [dict(requested_effort="max", effort="max")])
    assert dashboard.collect(tmp_path)[0]["effort"] == "max"


def test_dashboard_javascript_parses():
    import subprocess

    script = dashboard.render([]).split("<script>", 1)[1].split("</script>", 1)[0]
    subprocess.run(
        ["node", "--check"], input=script, text=True, check=True, capture_output=True
    )
