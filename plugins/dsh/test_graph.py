import pytest

from graph import check_cycles, dependencies


def test_empty_members():
    assert dependencies([]) == {}


def test_stage_one_without_after_has_no_dependencies():
    members = [{"stage": 1}, {"stage": 1}]
    assert dependencies(members) == {1: set(), 2: set()}


def test_after_links_direct_stage_one_prerequisite():
    members = [
        {"stage": 1, "name": "build"},
        {"stage": 1, "name": "test", "after": ["build"]},
        {"stage": 1, "name": "package", "after": ["test"]},
    ]
    assert dependencies(members) == {1: set(), 2: {1}, 3: {2}}


def test_forward_reference_is_valid():
    members = [
        {"stage": 1, "name": "consumer", "after": ["producer"]},
        {"stage": 1, "name": "producer"},
    ]
    assert dependencies(members) == {1: {2}, 2: set()}


def test_stage_two_waits_on_all_stage_one_members():
    members = [
        {"stage": 1, "name": "build"},
        {"stage": 1},
        {"stage": 2, "name": "deploy"},
    ]
    assert dependencies(members) == {1: set(), 2: set(), 3: {1, 2}}


def test_stage_two_after_combines_stage_one_and_stage_two_prerequisites():
    members = [
        {"stage": 1, "name": "build"},
        {"stage": 2, "name": "deploy"},
        {"stage": 2, "name": "verify", "after": ["deploy"]},
    ]
    assert dependencies(members) == {1: set(), 2: {1}, 3: {1, 2}}


def test_stage_two_after_stage_one_is_subsumed_by_implicit_wait():
    members = [
        {"stage": 1, "name": "build"},
        {"stage": 1, "name": "test"},
        {"stage": 2, "name": "deploy", "after": ["build"]},
    ]
    assert dependencies(members) == {1: set(), 2: set(), 3: {1, 2}}


def test_stage_two_forward_reference_without_stage_one():
    members = [
        {"stage": 2, "name": "deploy", "after": ["verify"]},
        {"stage": 2, "name": "verify"},
    ]
    assert dependencies(members) == {1: {2}, 2: set()}


@pytest.mark.parametrize("name", ["A", "a", "Z0_-q", "A" * 32])
def test_valid_names(name):
    assert dependencies([{"stage": 1, "name": name}]) == {1: set()}


@pytest.mark.parametrize(
    "name",
    ["", "0abc", "_abc", "-abc", "a b", "a.b", "a/b", "A" * 33, "\u00e9"],
)
def test_invalid_name_raises_value_error(name):
    with pytest.raises(ValueError):
        dependencies([{"stage": 1, "name": name}])


def test_duplicate_names_raise_value_error():
    members = [
        {"stage": 1, "name": "build"},
        {"stage": 2, "name": "build"},
    ]
    with pytest.raises(ValueError):
        dependencies(members)


def test_unknown_after_reference_raises_value_error():
    members = [{"stage": 1, "name": "build", "after": ["missing"]}]
    with pytest.raises(ValueError):
        dependencies(members)


def test_after_cannot_reference_unnamed_member():
    members = [
        {"stage": 1},
        {"stage": 1, "name": "build", "after": ["missing"]},
    ]
    with pytest.raises(ValueError):
        dependencies(members)


def test_duplicate_after_names_raise_value_error():
    members = [
        {"stage": 1, "name": "build"},
        {"stage": 1, "name": "test", "after": ["build", "build"]},
    ]
    with pytest.raises(ValueError):
        dependencies(members)


@pytest.mark.parametrize("after", ["build", [1], None])
def test_invalid_after_type_raises_value_error(after):
    members = [
        {"stage": 1, "name": "build"},
        {"stage": 1, "name": "test", "after": after},
    ]
    with pytest.raises(ValueError):
        dependencies(members)


def test_self_reference_is_a_cycle():
    members = [{"stage": 1, "name": "build", "after": ["build"]}]
    with pytest.raises(ValueError):
        dependencies(members)


def test_stage_one_cycle_raises_value_error():
    members = [
        {"stage": 1, "name": "a", "after": ["b"]},
        {"stage": 1, "name": "b", "after": ["a"]},
    ]
    with pytest.raises(ValueError):
        dependencies(members)


def test_stage_two_cycle_raises_value_error():
    members = [
        {"stage": 2, "name": "a", "after": ["b"]},
        {"stage": 2, "name": "b", "after": ["a"]},
    ]
    with pytest.raises(ValueError):
        dependencies(members)


def test_mixed_stage_cycle_raises_value_error():
    members = [
        {"stage": 1, "name": "a", "after": ["b"]},
        {"stage": 2, "name": "b"},
    ]
    with pytest.raises(ValueError):
        dependencies(members)


def test_check_cycles_accepts_acyclic_edges():
    check_cycles({})
    check_cycles({1: set(), 2: {1}, 3: {1, 2}})


@pytest.mark.parametrize(
    "edges",
    [
        {1: {1}},
        {1: {2}, 2: {1}},
        {1: {3}, 2: {1}, 3: {2}},
        {1: set(), 2: {1}, 3: {4}, 4: {3}},
    ],
)
def test_check_cycles_rejects_cycles(edges):
    with pytest.raises(ValueError):
        check_cycles(edges)
