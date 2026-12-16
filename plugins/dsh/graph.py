"""Dependency graph validation and construction."""

import re
from graphlib import TopologicalSorter

__all__ = ["dependencies", "check_cycles"]

_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")


def _valid_name(value):
    return isinstance(value, str) and _NAME_RE.fullmatch(value) is not None


def check_cycles(edges):
    """Raise ValueError if the directed dependency graph contains a cycle."""
    TopologicalSorter(edges).prepare()


def dependencies(members):
    """Build a 1-based dependency map from normalized member dicts."""
    if not isinstance(members, list) or len(members) > 4:
        raise ValueError("members must be a list of at most 4 dicts")

    stages = {}
    names = {}
    for index, member in enumerate(members, start=1):
        if not isinstance(member, dict):
            raise ValueError("each member must be a dict")
        if "stage" not in member:
            raise ValueError("each member must specify a stage")
        stage = member["stage"]
        if type(stage) is not int or stage not in (1, 2):
            raise ValueError("stage must be 1 or 2")
        stages[index] = stage

        if "name" in member:
            name = member["name"]
            if not _valid_name(name):
                raise ValueError("invalid member name")
            if name in names:
                raise ValueError("duplicate member name")
            names[name] = index

    edges = {index: set() for index in range(1, len(members) + 1)}

    stage_one = {index for index, stage in stages.items() if stage == 1}
    for index, stage in stages.items():
        if stage == 2:
            edges[index].update(stage_one)

    for index, member in enumerate(members, start=1):
        if "after" not in member:
            continue
        after = member["after"]
        if not isinstance(after, list):
            raise ValueError("after must be a list of names")
        seen = set()
        for reference in after:
            if not _valid_name(reference):
                raise ValueError("invalid name in after")
            if reference in seen:
                raise ValueError("duplicate name in after")
            seen.add(reference)
            if reference not in names:
                raise ValueError("after references an unknown member")
            target = names[reference]
            if target == index:
                raise ValueError("member cannot depend on itself")
            edges[index].add(target)

    check_cycles(edges)
    return edges
