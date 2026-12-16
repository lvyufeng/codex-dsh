"""Continue only an explicitly truncated turn with a confirmed, resumable session."""


def rounds(history):
    return sum(1 + int(bool(row.get("continued"))) for row in history)


def finish_turn(root, model, prompt, session, worker, *, allow, validate=None):
    row = worker(root, model, prompt, session)
    if not (
        allow
        and row.get("reason") == "max-tokens"
        and row.get("session")
        and (not session or row["session"] == session)
        and row.get("cleanup", True)
        and row.get("code") != 124
        and not (root / "cancel").exists()
    ):
        return row
    if validate:
        try:
            validate()
        except ValueError:
            row.update(code=1, reason="invalid partial output")
            return row
    if (root / "cancel").exists():
        return row
    retry = worker(
        root,
        model,
        "The previous turn reached its output limit. Continue from existing progress in the same scope. "
        "Preserve completed work. Finish now and give only the requested short response. "
        "Keep all original restrictions and response formats. Do not run commands or delegate.",
        row["session"],
    )
    retry["continued"] = True
    if retry.get("reason") == "max-tokens":
        retry.update(code=1, summary="")
    retry["seconds"] = round(row.get("seconds", 0) + retry.get("seconds", 0), 2)
    retry["tools"] = row.get("tools", 0) + retry.get("tools", 0)
    retry["prior_pool_hit"] = bool(row.get("pool_hit"))
    if retry.get("reason") == "completed" and retry.get("session") != row["session"]:
        retry.update(code=1, reason="session-mismatch", summary="")
    return retry
