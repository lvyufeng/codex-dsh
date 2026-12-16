#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
root=$(pwd -P)
cfg="$HOME/.config/codex-dsh"
if [ -f "$cfg/mcp-python" ]; then
    default_python=$(cat "$cfg/mcp-python")
else
    default_python=$(command -v python3)
fi
python=${CODEX_DSH_MCP_PYTHON:-$default_python}
worker=${CODEX_DSH_WORKER_PYTHON:-$(command -v python3)}
"$python" -B -c 'from mcp.server.mcpserver import MCPServer'
"$worker" -B -c 'import sys, yaml; assert sys.version_info >= (3, 10)'
command -v codex >/dev/null
command -v dsh >/dev/null
"$python" -B scripts/setup_mcp.py --check
mkdir -p "$cfg" "$HOME/.local/bin"
cli="$HOME/.local/bin/codex-dsh"
if [ -e "$cli" ] || [ -L "$cli" ]; then
    "$worker" -B - "$cli" "$root" <<'PY'
from pathlib import Path
import sys
cli=Path(sys.argv[1])
app=Path(sys.argv[2])/"plugins/dsh"
if not cli.is_symlink() or cli.resolve() not in (app/"cli.py",app/"launcher.sh"):
    raise SystemExit("Existing codex-dsh entry belongs to another installation")
PY
fi
printf '%s\n' "$python" > "$cfg/mcp-python"
printf '%s\n' "$worker" > "$cfg/worker-python"
printf '%s\n' "$root/plugins/dsh" > "$cfg/plugin-root"
{
    for tool in git node dsh; do
        if path=$(command -v "$tool"); then dirname "$path"; fi
    done
} > "$cfg/tool-dirs"
ln -sfn "$root/plugins/dsh/launcher.sh" "$cli"
codex plugin marketplace add "$root" --json
codex plugin add dsh@devbox-local --json
"$python" -B scripts/setup_mcp.py
codex mcp get dsh --json
"$worker" -B scripts/setup_policy.py
