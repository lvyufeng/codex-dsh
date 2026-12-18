"""Register DSH in user settings so existing threads can discover its tools."""

import json
import os
import re
from pathlib import Path
import socket
import subprocess
import sys
import tomllib


VERSION = json.loads(
    (
        Path(__file__).resolve().parents[1] / "plugins/dsh/.codex-plugin/plugin.json"
    ).read_text()
)["version"]


def registration(home):
    return dict(
        enabled=True,
        env={"CODEX_DSH_MCP_VERSION": VERSION},
        command=str(home / ".local/bin/codex-dsh"),
        args=["serve"],
        startup_timeout_sec=20,
        tool_timeout_sec=2520,
    )


def validate(config, value):
    current = tomllib.loads(config).get("mcp_servers", {}).get("dsh")
    if current is None:
        return False
    # Accept older installer-owned registrations. Keep all unrelated settings intact.
    normalized = {"enabled": True, **current}
    if normalized.get("tool_timeout_sec") == 1140:
        normalized["tool_timeout_sec"] = value["tool_timeout_sec"]
    if set(normalized.get("env", {})) <= {"CODEX_DSH_MCP_VERSION"}:
        normalized["env"] = value["env"]
    if normalized != value:
        raise ValueError("Existing mcp_servers.dsh differs. Leaving it unchanged.")
    return True


def install_offline(target, value):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a+", encoding="utf-8") as f:
        f.seek(0)
        before = f.read()
        if validate(before, value):
            if tomllib.loads(before)["mcp_servers"]["dsh"]["tool_timeout_sec"] == 1140:
                updated = re.sub(
                    r"(?m)(^\[mcp_servers\.dsh\][^\n]*\n(?:[^\[\n][^\n]*\n|\n)*?[\t ]*tool_timeout_sec[\t ]*=[\t ]*)1140\b",
                    lambda m: m[1] + str(value["tool_timeout_sec"]),
                    before,
                )
                old = tomllib.loads(before)
                old["mcp_servers"]["dsh"]["tool_timeout_sec"] = value[
                    "tool_timeout_sec"
                ]
                if tomllib.loads(updated) != old:
                    raise ValueError("Cannot isolate DSH timeout setting")
                before = updated
            old = tomllib.loads(before)
            registration = old["mcp_servers"]["dsh"]
            if registration.get("env") != value["env"]:
                if "env" not in registration:
                    updated = re.sub(
                        r"(?m)^\[mcp_servers\.dsh\][^\n]*",
                        lambda m: (
                            m[0]
                            + '\nenv = { CODEX_DSH_MCP_VERSION = "'
                            + VERSION
                            + '" }'
                        ),
                        before,
                        count=1,
                    )
                else:
                    updated = re.sub(
                        r"""(?m)(\bCODEX_DSH_MCP_VERSION\s*=\s*)["'][^"'\n]*["']""",
                        lambda m: m[1] + '"' + VERSION + '"',
                        before,
                    )
                registration["env"] = value["env"]
                if tomllib.loads(updated) != old:
                    raise ValueError("Cannot isolate DSH version setting")
                before = updated
            f.seek(0)
            if f.read() != before:
                target.write_text(before)
            return
        block = "\n[mcp_servers.dsh]\n" + "".join(
            f"{k} = {json.dumps(v, ensure_ascii=False)}\n"
            for k, v in value.items()
            if k != "env"
        )
        block += f'env.CODEX_DSH_MCP_VERSION = "{VERSION}"\n'
        validate(before + block, value)
        f.write(block)


def reload_desktop(path, value):
    import websocket

    # The daemon's control socket speaks WebSocket, not newline-delimited stdio.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.connect(path)
        ws = websocket.create_connection(
            "ws://localhost/", socket=sock, suppress_origin=True, timeout=15
        )

        def request(seq, method, params=None):
            msg = dict(id=seq, method=method)
            if params is not None:
                msg["params"] = params
            ws.send(json.dumps(msg))
            while True:
                reply = json.loads(ws.recv())
                if reply.get("id") == seq and "method" not in reply:
                    if "error" in reply:
                        raise RuntimeError(f"Desktop rejected {method}")
                    return reply["result"]

        try:
            request(
                1,
                "initialize",
                dict(
                    clientInfo=dict(name="codex-dsh-install", version=VERSION),
                    capabilities=dict(experimentalApi=True, requestAttestation=False),
                ),
            )
            ws.send(json.dumps(dict(method="initialized")))
            request(
                2,
                "config/batchWrite",
                dict(
                    edits=[
                        dict(
                            keyPath="mcp_servers.dsh",
                            value=value,
                            mergeStrategy="upsert",
                        )
                    ],
                    reloadUserConfig=True,
                ),
            )
            request(3, "config/mcpServer/reload")
        finally:
            ws.close()


def main():
    os.umask(0o077)
    home = Path.home()
    target = Path(os.environ.get("CODEX_HOME", home / ".codex")) / "config.toml"
    value = registration(home)
    validate(target.read_text() if target.exists() else "", value)
    if "--check" in sys.argv:
        return
    result = subprocess.run(
        ["codex", "app-server", "daemon", "version"], capture_output=True, text=True
    )
    daemon = json.loads(result.stdout) if result.returncode == 0 else {}
    if daemon.get("status") == "running" and daemon.get("socketPath"):
        try:
            reload_desktop(daemon["socketPath"], value)
        except ImportError:
            print(
                "Desktop hot reload requires websocket-client. Registration will apply on next startup.",
                file=sys.stderr,
            )
        else:
            if not validate(target.read_text(), value):
                raise RuntimeError("Desktop did not register DSH in user settings")
            return
    install_offline(target, value)


if __name__ == "__main__":
    main()
