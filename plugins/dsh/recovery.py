"""Continue a truncated or safely stopped turn with a confirmed, resumable session."""


def rounds(history):
    return sum(1 + int(bool(row.get("continued"))) for row in history)


def _confirmed_timeout(row, model):
    return (
        row.get("backend") == "acp"
        and row.get("reason") == "timeout"
        and row.get("timeout_kind") in ("idle", "hard")
        and row.get("safe_resume") is True
        and row.get("code") == 124
        and row.get("cleanup") is True
        and row.get("effort") == "max"
        and row.get("model") == model
    )


def finish_turn(root, model, prompt, session, worker, *, allow, validate=None):
    row = worker(root, model, prompt, session)
    truncated = row.get("reason") == "max-tokens" and row.get("code") != 124
    timeout = _confirmed_timeout(row, model)
    if not (
        allow
        and (truncated or timeout)
        and row.get("session")
        and (not session or row["session"] == session)
        and row.get("cleanup", True)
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
    cause = "timed out" if timeout else "reached its output limit"
    continuation = (
        f"The previous turn {cause}. Continue from existing progress in the same scope. "
        "Preserve completed work. Finish now and give only the requested short response. "
        "Keep all original restrictions and response formats. Do not run commands or delegate."
    )
    retry = worker(root, model, continuation, row["session"])
    retry["continued"] = True
    if timeout:
        retry["recovered_timeout"] = row["timeout_kind"]
    if retry.get("reason") in ("max-tokens", "timeout"):
        retry.update(code=1, summary="")
    retry["seconds"] = round(row.get("seconds", 0) + retry.get("seconds", 0), 2)
    retry["tools"] = row.get("tools", 0) + retry.get("tools", 0)
    retry["prior_pool_hit"] = bool(row.get("pool_hit"))
    if retry.get("reason") == "completed" and retry.get("session") != row["session"]:
        retry.update(code=1, reason="session-mismatch", summary="")
    return retry
