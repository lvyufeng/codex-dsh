#!/bin/sh
set -eu
config="$HOME/.config/codex-dsh"
python=$(cat "$config/worker-python")
app=$(cat "$config/plugin-root")
while IFS= read -r directory; do
    case "$directory" in
        /*) PATH="$directory:$PATH" ;;
    esac
done < "$config/tool-dirs"
export PATH
exec "$python" -B "$app/cli.py" "$@"
