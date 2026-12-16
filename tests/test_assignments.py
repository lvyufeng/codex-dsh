import pytest

from assignments import validate_members


def test_success_normalizes_flattens_and_preserves_order():
    raw = [
        {"task": " first ", "files": ["a.py"], "stage": 1},
        {"task": "second", "files": ["b.py"], "create": ["c.py"], "stage": 2},
        {"task": " read only ", "create": ["d.py", "e.py"]},
    ]
    normalized, files, create = validate_members(raw)
    assert normalized == [
        {"task": "first", "files": ["a.py"], "create": [], "stage": 1},
        {"task": "second", "files": ["b.py"], "create": ["c.py"], "stage": 2},
        {"task": "read only", "files": [], "create": ["d.py", "e.py"], "stage": 1},
    ]
    assert files == ["a.py", "b.py"]
    assert create == ["c.py", "d.py", "e.py"]
    assert normalized is not raw
    assert raw[0]["task"] == " first "


def test_success_allows_mixed_stages_when_some_member_is_stage_one():
    normalized, _, _ = validate_members(
        [{"task": "one", "stage": 1}, {"task": "two", "stage": 2}]
    )
    assert [m["stage"] for m in normalized] == [1, 2]


@pytest.mark.parametrize(
    "raw",
    [
        [{"task": "a", "stage": 2}, {"task": "b", "stage": 2}],
        [{"task": "a", "stage": True}, {"task": "b", "stage": 1}],
        [{"task": "a", "stage": 3}, {"task": "b", "stage": 1}],
        [{"task": ""}, {"task": "b", "stage": 1}],
        [{"task": "a"}, {"task": "b", "stage": 1, "extra": 1}],
        [{"task": "a"}, {"task": "b", "stage": 1, "files": ["x", "x"]}],
        [{"task": "a", "files": ["x"]}, {"task": "b", "stage": 1, "files": ["x"]}],
        [{"task": "a", "files": ["x"]}, {"task": "b", "stage": 1, "create": ["x"]}],
        [{"task": "a", "create": ["x", "x"]}, {"task": "b", "stage": 1}],
        [{"task": "a"}],
        [{"task": "a"}, {"task": "b"}, {"task": "c"}, {"task": "d"}, {"task": "e"}],
        "not-a-list",
    ],
)
def test_rejects_malformed_inputs(raw):
    with pytest.raises(ValueError):
        validate_members(raw)
