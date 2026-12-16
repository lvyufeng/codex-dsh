# Contributing to codex-dsh

The offline suite uses fake workers. You can run it without a model account, Codex installation or DSH credentials.

## Development environment

Use Linux, Git, Python 3.12, Node.js 24, Make and Bubblewrap. Install pytest for the system Python as well as the development environment. The verifier runs `/usr/bin/python3` and expects a Node binary under `/usr`. On Ubuntu, install `python3-pytest`, `python3-venv`, `bubblewrap` and `make` with the system package manager.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
ruff check .
ruff format --check .
python -B -m pytest -q -p no:cacheprovider
```

For plugin discovery and transport changes, follow the [installation guide](docs/installation.md) and run the optional smoke test on a configured host. Keep live model tests separate from CI.

## Repository layout

| Path | Purpose |
| --- | --- |
| [plugins/dsh/](plugins/dsh/) | Plugin manifest, skill, MCP server, ACP executor and dashboard |
| [scripts/](scripts/) | Installer helpers and installed-host smoke test |
| [tests/](tests/) | Offline tests for isolation, orchestration, transports and installation |
| [docs/](docs/) | Setup, usage and verification notes |
| [.agents/plugins/](.agents/plugins/) | Local marketplace registration |

## Before opening a pull request

- Explain the behavior change and how you verified it. Add a regression test when fixing a bug.
- Keep edits scoped. Check that cancellation, bounded file access and independent review still work.
- Preserve [third-party attribution](plugins/dsh/vendor/NOTICE.md) when updating vendored code.
- Use synthetic examples. Keep live prompts, job files, credentials and private paths out of issues and patches.
- Update the usage guide when changing a tool or its defaults. Bump the plugin version when changing its tool schema so existing hosts reload it.
