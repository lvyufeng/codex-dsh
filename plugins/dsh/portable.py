"""Bounded native checks in a disposable macOS sandbox and project build discovery."""

import json
from pathlib import Path
import re
import subprocess
import tempfile
from diagnosis import mismatch

CPP = (".cpp", ".cc", ".cxx")
HEADERS = (".hpp", ".hh", ".hxx", ".h", ".inc")
CLT = Path("/Library/Developer/CommandLineTools")
CMAKE = Path("/opt/homebrew/bin/cmake")


def discover(case, tree):
    """Only infer conventional test targets from immutable tracked build definitions."""
    if case["mode"] == "inspect" or case.get("patch_only"):
        return
    target = case.get("build_target")
    auto = not target
    if auto and (
        case.get("test")
        or case.get("examples")
        or not any(
            n.endswith(CPP + HEADERS + (".c",)) for n in case["files"] + case["create"]
        )
    ):
        return
    if "Makefile" in tree:
        if auto:
            match = re.search(rb"(?m)^(check|test)[ \t]*:", tree["Makefile"])
            if not match:
                return
            target = match[1].decode()
    elif "CMakeLists.txt" in tree:
        if auto:
            if not re.search(rb"(?im)^\s*add_test\s*\(", tree["CMakeLists.txt"]):
                return
            target = "test"
        case["cmake"] = True
    elif auto:
        return
    else:
        raise ValueError("Project build requires a tracked Makefile or CMakeLists.txt")
    if {"Makefile", "CMakeLists.txt"} & set(case["files"] + case["create"]):
        if auto:
            case.pop("cmake", None)
            return
        raise ValueError("Build definitions must be read-only")
    case["build_target"] = target
    case["auto_build"] = auto


def build_script(case):
    if not case.get("cmake"):
        return 'exec make --no-print-directory -- "$1"'
    if case["build_target"] == "test":
        return "cmake -S . -B out && cmake --build out && cd out && exec ctest --no-tests=error --output-on-failure"
    return 'cmake -S . -B out && exec cmake --build out --target "$1"'


def mac_command(root, scratch, argv):
    tmp = str(Path(scratch).resolve())
    paths = [Path(root), Path(tmp), CLT]
    if CMAKE.exists():
        paths.append(CMAKE.resolve().parent.parent)
    reads = " ".join("(subpath " + json.dumps(str(p.resolve())) + ")" for p in paths)
    profile = f"""(version 1)
(deny default)
(allow process* sysctl-read mach-lookup file-read-metadata)
(allow file-read* (literal "/") (subpath "/System") (subpath "/usr") (subpath "/bin")
 (subpath "/Library/Apple") (subpath "/private/etc") (subpath "/dev") {reads})
(allow file-write* (literal "/dev/null") (subpath {json.dumps(tmp)}))"""
    path = str(CLT / "usr/bin") + ":/usr/bin:/bin"
    if CMAKE.exists():
        path += ":" + str(CMAKE.resolve().parent)
    env = dict(
        PATH=path,
        HOME=tmp,
        TMPDIR=tmp,
        SDKROOT=str(CLT / "SDKs/MacOSX.sdk"),
        CLANG_MODULE_CACHE_PATH=tmp + "/modules",
    )
    return ["/usr/bin/sandbox-exec", "-p", profile, *argv], env


def mac_native(case, root):
    def result(code, tail="", passed=0, failed=0):
        return dict(code=code, tail=tail, passed=passed, failed=failed)

    items = case.get("examples") or []
    target = case.get("_compile") or case.get("test") or items[0][0]
    if target.endswith(".java"):
        return result(125, "No isolated JDK")
    cpp = target.endswith(CPP + HEADERS)
    suffix = CPP if cpp else (".c",)
    selected = case["files"] + case["create"] + case["support"] + [target]
    names = sorted({n for n in selected if n.endswith(suffix) and (root / n).is_file()})
    if case.get("_compile") and cpp:
        names += sorted(
            {n for n in selected if n.endswith(HEADERS) and (root / n).is_file()}
        )
    if not names or (not case.get("_compile") and not (root / target).is_file()):
        return result(2, "Missing source before creation")
    with tempfile.TemporaryDirectory(dir=root.parent) as scratch:
        exe = str(Path(scratch).resolve() / "check")
        args = ["clang++", "-std=c++17", "-x", "c++"] if cpp else ["clang", "-std=c11"]
        args += [
            "-I.",
            "-Iinclude",
            *sorted(
                {
                    "-I" + str(Path(n).parent)
                    for n in names + case["support"] + case.get("context", [])
                    if n in names or n.endswith(HEADERS)
                }
            ),
        ]
        args += ["./" + n for n in names]
        args += ["-fsyntax-only"] if case.get("_compile") else ["-o", exe]

        def invoke(argv, data=b""):
            cmd, env = mac_command(root, scratch, argv)
            return subprocess.run(
                cmd, cwd=root, env=env, input=data, capture_output=True, timeout=20
            )

        try:
            proc = invoke(args)
            if proc.returncode:
                err = proc.stderr.decode(errors="replace")
                if (
                    "error:" not in err
                    or "file not found" in err
                    or "SDK" in err
                    and "not found" in err
                ):
                    return result(125, "Native environment unavailable")
                return result(2, "Compilation failed: " + err[:300])
            if case.get("_compile"):
                return result(0)
            for i, item in enumerate(items or [None]):
                proc = invoke([exe], item[2][0].encode() if item else b"")
                if proc.returncode or item and proc.stdout != item[3].encode():
                    return result(
                        1,
                        mismatch(i, item[3].encode(), proc.stdout)
                        if item and not proc.returncode
                        else "Native test failed",
                        i,
                        max(len(items), 1) - i,
                    )
            return result(0, passed=max(1, len(items)))
        except subprocess.TimeoutExpired:
            return result(124, "Native check timeout")
        except OSError:
            return result(125, "Native runtime unavailable")
