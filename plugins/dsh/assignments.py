from graph import dependencies


def validate_members(members):
    if not isinstance(members, list) or not 2 <= len(members) <= 4:
        raise ValueError("members must be a list of 2-4 dicts")
    normalized, files, create, seen = [], [], [], set()
    has_stage_one = False
    for member in members:
        if not isinstance(member, dict):
            raise ValueError("each member must be a dict")
        if set(member) - {"task", "files", "create", "stage", "name", "after", "model"}:
            raise ValueError("unknown member key")
        if "model" in member and member["model"] not in (
            "deepseek-v4.1-flash",
            "minimax-m4",
        ):
            raise ValueError("Only Flash and M4 are supported")
        task = member.get("task")
        if not isinstance(task, str):
            raise ValueError("task must be a string")
        task = task.strip()
        if not task or len(task) > 1200:
            raise ValueError("task must be 1-1200 characters")
        member_files = member.get("files", [])
        member_create = member.get("create", [])
        if not isinstance(member_files, list) or not isinstance(member_create, list):
            raise ValueError("files and create must be lists")
        if not all(isinstance(path, str) for path in member_files + member_create):
            raise ValueError("paths must be strings")
        stage = member.get("stage", 1)
        if isinstance(stage, bool) or not isinstance(stage, int) or stage not in (1, 2):
            raise ValueError("stage must be 1 or 2")
        for path in member_files + member_create:
            if path in seen:
                raise ValueError("duplicate path")
            seen.add(path)
        has_stage_one = has_stage_one or stage == 1
        normalized.append(
            {
                "task": task,
                "files": list(member_files),
                "create": list(member_create),
                "stage": stage,
                **{k: member[k] for k in ("name", "after", "model") if k in member},
            }
        )
        files.extend(member_files)
        create.extend(member_create)
    if not has_stage_one:
        raise ValueError("at least one member must use stage 1")
    dependencies(normalized)
    return normalized, files, create
