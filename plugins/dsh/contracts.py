"""Isolated Bash harnesses and offline JSON Schema contracts."""

import json
import subprocess
import sys
from diagnosis import mismatch
from portable import mac_command


def result(code, note="", passed=0, **fields):
    return dict(code=code, tail=note, passed=passed, failed=int(code == 1), **fields)


def bash(case, root, scratch, sandbox):
    items = case.get("examples") or []
    targets = items or [None] * len(case.get("matched_tests") or [case["test"]])
    for i, item in enumerate(targets):
        target = item[0] if item else (case.get("matched_tests") or [case["test"]])[i]
        if not (root / target).is_file():
            return result(2, "Missing script before creation")
        args = ["/bin/bash", "--noprofile", "--norc", "./" + target]
        if sys.platform == "darwin":
            cmd, env = mac_command(root, scratch, args)
        else:
            cmd = sandbox + ["--", *args]
            env = {"PATH": "/usr/bin:/bin", "HOME": "/tmp", "TMPDIR": "/tmp"}
        try:
            proc = subprocess.run(
                cmd,
                cwd=root,
                env=env,
                input=item[2][0].encode() if item else b"",
                capture_output=True,
                timeout=8,
            )
        except (OSError, subprocess.TimeoutExpired):
            return result(125, "Bash sandbox unavailable or timed out")
        if proc.returncode in (126, 127) or proc.stderr.startswith(
            (b"bwrap:", b"sandbox-exec:")
        ):
            return result(125, "Bash environment unavailable")
        if proc.returncode:
            return result(1, f"Bash case #{i + 1} exit {proc.returncode}", i)
        if item and proc.stdout != item[3].encode():
            return result(1, mismatch(i, item[3].encode(), proc.stdout), i)
    return result(0, passed=len(targets))


_SCHEMA = """
import json,sys
from jsonschema import validators
schema,data=json.load(sys.stdin)
def offline(x):
    if isinstance(x,dict):
        for key,v in x.items():
            if key in ('$ref','$dynamicRef','$recursiveRef') and not str(v).startswith('#'):
                raise ValueError()
            offline(v)
    if isinstance(x,list):
        for v in x:offline(v)
offline(schema)
if not isinstance(schema,dict) or not schema.keys()-{'$schema','title','description','$id','$defs','definitions'}:
    raise ValueError()
validator=validators.validator_for(schema,default=None) if '$schema' in schema else validators.Draft202012Validator
validator.check_schema(schema)
error=next(validator(schema).iter_errors(data),None)
if error:
    print(error.validator)
    sys.exit(3)
"""


def schema(case, root):
    target = (case["files"] + case["create"])[0]
    try:
        contract = json.loads((root / case["test"]).read_bytes())
    except (ValueError, OSError, RecursionError):
        return result(125, "Invalid schema")
    try:
        data = json.loads((root / target).read_bytes())
    except (ValueError, OSError, RecursionError):
        return result(1, "Missing or invalid JSON")
    try:
        p = subprocess.run(
            [sys.executable, "-I", "-B", "-c", _SCHEMA],
            input=json.dumps([contract, data]).encode(),
            capture_output=True,
            timeout=8,
        )
    except (OSError, subprocess.TimeoutExpired, RecursionError):
        return result(125, "Schema check unavailable")
    if p.returncode == 3:
        key = p.stdout.strip().decode(errors="replace")
        return result(
            1,
            "JSON schema mismatch: "
            + (
                key
                if key
                in {
                    "required",
                    "type",
                    "enum",
                    "minimum",
                    "maximum",
                    "additionalProperties",
                    "pattern",
                    "items",
                }
                else "constraint"
            ),
        )
    return (
        result(125, "Schema validator unavailable or invalid schema")
        if p.returncode
        else result(0, passed=1)
    )
