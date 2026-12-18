# codex-dsh

[![CI](https://github.com/lvyufeng/codex-dsh/actions/workflows/ci.yml/badge.svg)](https://github.com/lvyufeng/codex-dsh/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[简体中文](README_zh.md) · [Installation](docs/installation.md) · [Tool reference](docs/usage.md) · [Contributing](CONTRIBUTING.md)

Delegate coding tasks from **Codex** to **DeepSeek Harness (DSH)**. Codex sets the scope, decides the design and reviews the result. DSH workers inspect files, edit isolated copies and respond to test failures in their own sessions.

The plugin returns a compact summary, check counts and a small patch inline. The main conversation can request more evidence without loading every worker transcript.

The user policy delegates eligible work before broad investigation or editing. Two optional [local hooks](docs/installation.md#delegation-hooks) remind Codex at task start and intercept the first direct edit once if it skipped delegation. They never send code to a model.

**Verification in 0.10.0** — Auto and explicit edits search for companion tests. For Python code with no existing tests, supply [independent examples](docs/usage.md#independent-examples-and-patch-supplied-tests). To skip executable checks on a single job, use `mode="patch"`. Patch-supplied tests stay separate from independent checks.

**0.11.3** freezes local Python test dependencies, checks editable tests against their original versions and retries selected collection failures. [Verification details](docs/usage.md#automatic-verification)

**0.11.2** separates ACP queue time from execution and supports bounded same-session recovery after a confirmed timeout. [Timing and recovery](docs/usage.md)

**0.11.0** adds [standalone Java and C checks](docs/usage.md#standalone-java-and-c), structured dispatch diagnostics and separate counters for missing results and long-idle cache misses. Use a relative test filename or omit it. Never send a shell command in `test`.

## How it works

```mermaid
flowchart LR
    C[Codex] -->|Native MCP tools| P[codex-dsh]
    P -->|ACP| A[Flash worker]
    P -->|ACP| B[M4 worker]
    A --> R[Independent review]
    B --> R
    R --> V[Local checks]
    V -->|Patch and evidence| C
```

- **One task or a team.** Assign separate files to up to four members, including an optional independent reviewer. Express dependencies and reuse named sessions across related jobs.
- **Isolated changes.** Start with selected files. For cross-module fixes, verify against a frozen project tree and inspect the result in a detached Git worktree.
- **Bounded retries.** Match local companion tests, resume truncated work and send defects back to their owners. Codex handles conflicts, unclear requirements and final acceptance.
- **Local visibility.** Inspect progress and review outcomes in an offline dashboard. [Optional local accounting](docs/usage.md#optional-astra-accounting) shows per-session Astra usage, dispatch frequency, tool lookups and post-result work.

## Quick start

The tested setup uses Linux, Git, Python 3.12, Codex CLI with plugin support and a working [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) installation. **The current adapter requires a DSH Web profile with the Octopus provider and Max-capable model routes.** See [prerequisites and provider setup](docs/installation.md#prerequisites) before installing.

```sh
git clone https://github.com/lvyufeng/codex-dsh.git
cd codex-dsh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
CODEX_DSH_MCP_PYTHON="$PWD/.venv/bin/python" \
CODEX_DSH_WORKER_PYTHON="$PWD/.venv/bin/python" ./install.sh
```

The installer registers a user-level MCP server, installs the local plugin and updates delegation instructions in your Codex home. Keep the checkout in place. [Review the files it changes](docs/installation.md#what-changes).

Open the checkout in Codex. Try a read-only request using the public README.

> Use dsh_submit in inspect mode on README.md in this workspace. Summarize the installation requirements in three bullets. Do not edit files.

For a repair, give Codex the failing test, relevant paths and acceptance criteria. Only share files and diagnostics that your configured provider may process. Model calls may incur charges.

## Choose a tool

| Goal | Tool |
| --- | --- |
| Inspect files or produce a patch | `dsh_submit` |
| Run independent tasks together | `dsh_batch` |
| Coordinate workers for one goal | `dsh_swarm` |
| Collect, inspect, continue or stop a job | `dsh_result`, `dsh_evidence`, `dsh_followup`, `dsh_cancel` |
| Open a local operations report | `dsh_dashboard` |

See the [usage guide](docs/usage.md) for request examples, model settings, scope limits and recovery. The [verification notes](docs/verification.md) explain what the token measurements include and which costs remain unmeasured.

## Dashboard

Ask Codex to call `dsh_dashboard` and open the returned file. This preview uses synthetic jobs.

![Local dashboard showing worker dependencies, independent review, and verification results](assets/dashboard.png)

## Contributing and license

Start with [CONTRIBUTING.md](CONTRIBUTING.md). The offline test suite uses fake model workers. Read the [security guidance](SECURITY.md) before sharing diagnostics.

Released under the [MIT License](LICENSE). The bundled headless adapter retains its [upstream license](plugins/dsh/vendor/LICENSE) and [attribution](plugins/dsh/vendor/NOTICE.md).
