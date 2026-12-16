"""Review pages must preserve exact text and reject stale revisions."""

import json

import pytest

from brief import excerpt


@pytest.mark.parametrize("status", ["review", "unverified"])
@pytest.mark.parametrize("size", [9, 11993, 12001, 24567])
def test_review_pages(tmp_path, status, size):
    patch = "+你好 " + "a" * size + "\r\n-previous\n"
    (tmp_path / "candidate.patch").write_bytes(patch.encode())
    (tmp_path / "summary.json").write_text(json.dumps(dict(status=status, expected=3)))
    (tmp_path / "baseline.json").write_text('{"passed":0}')
    (tmp_path / "attempts.json").write_text(
        json.dumps([dict(code=0, reason="completed", test=dict(code=0, passed=3))])
    )
    full = ""
    while True:
        page = excerpt(tmp_path, "review", "", len(full))
        assert 0 < len(page["text"]) <= 12000
        full += page["text"]
        if page["next"] is None:
            break
        assert page["next"] == len(full)
    assert full == patch
    for match, offset in [("a", 0), ("", -1), ("", len(full))]:
        assert "error" in excerpt(tmp_path, "review", match, offset)
    (tmp_path / "summary.json").write_text('{"status":"escalate","expected":3}')
    assert "error" in excerpt(tmp_path, "review", "", 0)
