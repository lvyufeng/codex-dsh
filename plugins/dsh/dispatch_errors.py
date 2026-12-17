"""Report actionable input errors without echoing prompts or workspace data."""

import json


def failure_packet(arguments, cause):
    # Only known preflight errors establish that it is safe to correct the input.
    if not isinstance(arguments, dict):
        arguments = {}
    mode = arguments.get("mode")
    reason = str(cause) if type(cause) is ValueError else ""
    if mode == "inspect" and not (arguments.get("files") or arguments.get("context")):
        hint = "inspect needs files=[relative_path] and absolute workspace. For text only omit mode, workspace and test."
    elif mode == "inspect" and arguments.get("test"):
        hint = "Omit test for read-only inspect."
    elif (
        reason
        in {
            "Use a pytest module or Node test file and reserve select for pytest",
            "Expected a test source path",
            "Use a supported test source path",
        }
        or arguments.get("test")
        and (
            not isinstance(arguments["test"], str)
            or not arguments["test"].endswith(
                (".py", ".mjs", ".cjs", ".js", ".c", ".java")
            )
            or arguments["test"].startswith(("/", "-"))
            or any(x in arguments["test"] for x in (" ", ";", "|", "&", "\n"))
        )
    ):
        hint = "test is one relative .py/.js/.mjs/.cjs/.c/.java test file, never a command. Omit for discovery."
    elif reason in {
        "Expected a bounded regular source file without symlinks",
        "Expected a relative source or documentation path without private files",
        "Select distinct files and keep the test separate",
        "File tasks require the current workspace's absolute path",
        "Create only missing regular source paths",
        "Specify selected files or new files",
        "duplicate path",
        "unknown member key",
        "Review expects 1-3 parallel writers",
        "Provide a test for repair. Inspection cannot test or create files",
        "Provide the corresponding source for an explicit Java or C test",
        "Expected a tracked regular file",
        "Provide a task of 1 to 6000 characters",
        "Only Flash and M4 are supported",
        "Expected [file, main, [stdin], stdout]",
        "Expected [selected.py, public_function, args, expected]",
    }:
        hint = reason
    elif type(cause).__name__ == "ValidationError":
        hint = "Check the selected tool schema, parameter types and model enum."
    else:
        return json.dumps(
            dict(
                status="unknown",
                hint="Check job status before retrying. Do not replay an uncertain dispatch.",
            ),
            separators=(",", ":"),
        )
    return json.dumps(dict(status="invalid", hint=hint), separators=(",", ":"))
