"""Run standalone Java and C checks from a frozen snapshot on Linux."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from diagnosis import mismatch
from portable import CPP, HEADERS

IMAGE = Path.home() / ".config/codex-dsh/java-image"


def runtime(ext, root, sandbox):
    """Use only system compilers or the operator's explicitly pinned local JDK."""
    if sys.platform != "linux":
        return None
    tool = (
        "/usr/bin/gcc"
        if ext == ".c"
        else "/usr/bin/javac"
        if ext == ".java"
        else "/usr/bin/g++"
    )
    if Path(tool).is_file() and shutil.which("bwrap"):
        prefix = list(sandbox)
        if ext == ".java":
            for directory in Path("/etc").glob("java-*-openjdk"):
                if directory.is_dir():
                    prefix.extend(["--ro-bind", str(directory), str(directory)])
        if ext == ".java" and Path("/etc/alternatives").is_dir():
            for binary in ("java", "javac"):
                prefix.extend(
                    [
                        "--symlink",
                        str(Path("/usr/bin", binary).resolve()),
                        "/etc/alternatives/" + binary,
                    ]
                )
        return prefix + ["--"]
    if ext != ".java" or not IMAGE.is_file() or not Path("/usr/bin/docker").is_file():
        return None
    image = IMAGE.read_text().strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        return None
    return [
        "/usr/bin/docker",
        "--host",
        "unix:///var/run/docker.sock",
        "run",
        "--rm",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=128",
        "--memory=768m",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=128m",
        "--mount",
        f"type=bind,src={root},dst=/src,readonly",
        "-w",
        "/src",
        "-i",
        "--entrypoint",
        "/bin/sh",
        image,
    ]


def java_class(root, name):
    # Only pass a validated class name as one argv element.
    match = re.search(r"(?m)^\s*package\s+([\w.]+)\s*;", (root / name).read_text())
    main = ((match[1] + ".") if match else "") + Path(name).stem
    if not re.fullmatch(r"[\w$]+(?:\.[\w$]+)*", main):
        raise ValueError("Expected a Java class name")
    return main


def verify_native(case, root, sandbox, compile_only=False):
    test = case.get("test")
    examples = case.get("examples") or []
    target = test or (examples[0][0] if examples else case["_compile"])
    ext = Path(target).suffix
    prefix = runtime(ext, root, sandbox)

    def result(code, note, passed=0, failed=0):
        return dict(code=code, tail=note, passed=passed, failed=failed)

    if not prefix:
        return result(125, "No isolated compiler available")
    selected = case["files"] + case["create"] + case["support"] + [target]
    cpp = ext in CPP + HEADERS
    suffix = (CPP + HEADERS if compile_only else CPP) if cpp else ext
    names = list(
        dict.fromkeys(
            n for n in selected if n.endswith(suffix) and (root / n).is_file()
        )
    )
    if not names or (not compile_only and not (root / target).is_file()):
        return result(2, "Missing source before creation")
    files = ["/src/" + n for n in names]
    if ext == ".java":
        compiler = ["javac", "-proc:none", "-encoding", "UTF-8", "-d", "/tmp", *files]
        main = java_class(root, target) if not compile_only else ""
    else:
        includes = sorted(
            {
                "/src/" + str(Path(n).parent)
                for n in names + case["support"] + case.get("context", [])
                if n in names or n.endswith(HEADERS)
            }
        )
        compiler = (
            ["g++", "-std=c++17", "-x", "c++"] if cpp else ["gcc", "-std=c11"]
        ) + ["-I/src", "-I/src/include", *["-I" + p for p in includes], *files]
        compiler += ["-fsyntax-only"] if compile_only else ["-o", "/tmp/check", "-lm"]
        main = ""
    # Command text is constant. All filenames and class names are separate argv entries.
    script = (
        "main=$1; shift; ulimit -c 0; ulimit -f 32768; "
        'timeout -k 1 14 "$@" </dev/null >/tmp/compile.log 2>&1 || '
        '{ code=$?; [ "$code" -ne 124 ] || exit 124; head -c 400 /tmp/compile.log >&2; exit 81; }; '
    )

    if not compile_only:
        script += (
            'timeout -k 1 6 java -ea -cp /tmp "$main"'
            if ext == ".java"
            else "timeout -k 1 6 /tmp/check"
        )
        script += ' >/tmp/stdout 2>/dev/null || { code=$?; [ "$code" -ne 124 ] || exit 124; exit 82; }; head -c 8193 /tmp/stdout'
    shell = [] if prefix[0] == "/usr/bin/docker" else ["/bin/sh"]
    cmd = prefix + shell + ["-c", script, "verify", main, *compiler]
    passed = 0
    for item in examples or [None]:
        data = item[2][0].encode() if item else b""
        try:
            p = subprocess.run(
                cmd,
                cwd=root,
                input=data,
                capture_output=True,
                timeout=24,
                env={"PATH": "/usr/bin:/bin", "HOME": "/tmp", "LC_ALL": "C.UTF-8"},
            )
        except subprocess.TimeoutExpired:
            return result(124, "Native check timeout")
        except OSError:
            return result(125, "Native runtime unavailable")
        if p.returncode == 81 and b"No such file or directory" in p.stderr:
            return result(125, "Missing native dependency")
        if p.returncode == 81:
            return result(
                2, "Compilation failed: " + p.stderr.decode(errors="replace")[:300]
            )
        if p.returncode not in (0, 82):
            return result(
                124 if p.returncode == 124 else 125,
                "Native check unavailable or timed out",
            )
        if p.returncode == 82 or (item and p.stdout != item[3].encode()):
            return result(
                1,
                "Native test failed"
                if not item
                else mismatch(passed, item[3].encode(), p.stdout)
                if p.returncode == 0
                else f"Case #{passed + 1} main failed",
                passed,
                len(examples) - passed if item else 1,
            )
        passed += 1
    return result(0, "", passed)
