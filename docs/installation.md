# Installation

[README](../README.md) · [Usage](usage.md) · [Contributing](../CONTRIBUTING.md)

## Prerequisites

The tested host is Linux with Python 3.12. The plugin uses POSIX process control, Unix socket pairs and file locks. Project Make targets require Linux and Bubblewrap.

| Component | Requirement |
| --- | --- |
| Codex | A CLI with local plugin marketplaces and MCP support. Desktop hot reload was tested with Codex 0.177.3. |
| DSH | A working `dsh` executable on PATH, an initialized Web profile and an ACP profile for persistent teams. The tested DSH 0.2.2-rc.5 package declares Node.js 24.9 or later. |
| Provider | An authorized Octopus configuration in `~/.dsh/profiles/web/cordis.patch.yml`. Configure the `OCTOPUS_API_KEY` reference in DSH. The installer does not provision accounts, keys or models. |
| Models | `deepseek-v4.1-flash` and `minimax-m4`. The selected route must map `max` to `max`. Configure both for mixed teams. |
| Python | A virtual environment with the [runtime requirements](../requirements.txt). The MCP server imports `mcp.server.mcpserver.MCPServer`. |
| Verification | Git, Bubblewrap, Make for build targets, pytest for `/usr/bin/python3` and a Node binary under `/usr` for Node tests. |

A generic DSH installation without the Octopus profile requires adapter changes. Check that your host can resolve the credential through DSH. Never put a key in the repository or task text.

## Install from source

```sh
git clone https://github.com/lvyufeng/codex-dsh.git
cd codex-dsh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
CODEX_DSH_MCP_PYTHON="$PWD/.venv/bin/python" \
CODEX_DSH_WORKER_PYTHON="$PWD/.venv/bin/python" ./install.sh
```

The installer accepts distinct Python paths for the MCP host and worker. Using one environment is simpler. Keep both the checkout and the configured interpreters in place.

## What changes

- The local marketplace is named `devbox-local`. The installer enables `dsh@devbox-local` and registers the user-level `dsh` MCP server. The checkout path is local to your machine.
- `~/.local/bin/codex-dsh` links to the launcher. `~/.config/codex-dsh/` stores interpreter paths, the plugin directory and executable search directories.
- The installer updates the DSH delegation section in `$CODEX_HOME/AGENTS.md` (default `~/.codex/AGENTS.md`). Review the [policy](../scripts/setup_policy.py) before installation. The default instructions are in Simplified Chinese and apply across projects.
- On a running compatible Desktop daemon, the installer uses the local control socket to reload MCP settings. Other hosts load the configuration at startup.
- Jobs, source snapshots, reports and session references live under `~/.local/state/codex-dsh/`. DSH maintains its own history. Project-mode worktrees under `~/.codex/worktrees/` remain available after the job.

## Delegation hooks

The policy asks Codex to set acceptance criteria and delegate eligible work before broad reads or direct edits. Keep reasoning, sensitive work, independent checks and integration in the main conversation. Explicit user instructions take precedence.

Codex requires separate trust for the two bundled [hook definitions](../plugins/dsh/hooks/hooks.json). Review [the handler](../plugins/dsh/hooks/route.py) and use `/hooks` in Codex to inspect, trust or disable them. See the [Codex hook reference](https://developers.openai.com/codex/hooks/). The installer never grants trust. Review changes again when requested.

- `UserPromptSubmit` recognizes common English and Chinese work requests and adds a short reminder. It recognizes common opt-outs.
- `PreToolUse` records native submissions, follow-ups and result collection attempts. If none was observed in the turn, it denies the first direct patch or recognized Bash source edit once. This leaves a local recovery path for unavailable tools, sensitive work and essential intervention. An attempt before hook activation may be missed.

The handler reads the hook event locally. It starts no worker, makes no network calls and stores only empty per-turn markers named by a hash under `PLUGIN_DATA/routing`. Prompt events remove markers older than a day. With missing identifiers or plugin data it passes through. Shell detection is heuristic. The policy applies even when a client lacks hook support. No hook guarantees successful delegation.

## Java verifier

Linux installations can use a system JDK under /usr and Bubblewrap. If no system JDK is available, an operator may pin an existing, trusted image by placing its full `sha256:` image ID in `~/.config/codex-dsh/java-image`. The optional Docker path requires the local Unix socket, a JDK and standard shell utilities including timeout and head. It uses the caller's UID, a read-only source mount, a temporary build filesystem, disabled networking and `--pull=never`. No image is fetched by the verifier. For C, use GCC under /usr and Bubblewrap.

## Optional context management

On supporting Codex clients, [model_post_turn_compact_threshold_percent](https://developers.openai.com/codex/config-reference/) controls automatic history compaction after a response. The installer leaves that user preference alone. A value of 50 targets half the usable window. Compaction can itself cost tokens and can omit details. Keep important constraints in project instructions and evaluate subsequent low-hit input against completed tasks. Use 0 to turn off this additional trigger.

## Verify

```sh
codex plugin list -m devbox-local --json
codex mcp get dsh --json
```

In the target Codex conversation, ask for `dsh_dashboard`. It should return a local HTML path without a model call. This checks that the current thread can see the native tools. Then try the read-only example in the [README](../README.md).

For the optional installed-host smoke suite, run the following in a regular terminal.

```sh
"$(cat ~/.config/codex-dsh/mcp-python)" -B scripts/smoke.py
```

The smoke suite checks installed tool discovery and exercises fake DSH workers in disposable directories.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Codex lists the plugin but a thread has no DSH tools | Confirm `mcp_servers.dsh` is enabled. Reopen the thread if the host cannot reload its MCP configuration. Use native tools within Codex. |
| The installer reports an existing registration | Inspect it before proceeding. The installer preserves unrelated entries and disabled servers. |
| Max is unavailable or unconfirmed | Check that the selected Octopus model advertises the Max effort and DSH supports ACP configuration updates. |
| A repair is blocked | Verify the baseline failure, test selection and system test runner. Use edit mode for a green baseline. |
| Verification fails before a test runs | Check Bubblewrap support, the system Python test environment and the location of Node. |

## Update or uninstall

For an update, review upstream changes, run `git pull --ff-only` and repeat the installation with the same interpreter paths.

To disable the installed plugin and its explicit server registration, run the following in a terminal.

```sh
codex plugin remove dsh@devbox-local
codex mcp remove dsh
```

Remove the DSH section of your user instructions if no longer desired. Check for other users of the local marketplace before removing it. Inspect local job data, worktrees and launcher settings separately. The commands above leave those files in place.
