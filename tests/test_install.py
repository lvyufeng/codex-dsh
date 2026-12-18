"""Regression tests for user-level MCP registration and Codex dispatch policy."""

import sys
import tomllib

import pytest

import setup_mcp
import setup_policy


def test_offline_idempotence(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text("# keep\n[mcp_servers.other]\ncommand='other'\n")
    value = setup_mcp.registration(tmp_path)
    setup_mcp.install_offline(config, value)
    before = config.read_bytes()
    setup_mcp.install_offline(config, value)
    assert config.read_bytes() == before and before.startswith(b"# keep")
    assert tomllib.loads(config.read_text())["mcp_servers"] == dict(
        other=dict(command="other"), dsh=value
    )


def test_preserve_conflicting_server(tmp_path):
    config = tmp_path / "config.toml"
    original = "[mcp_servers.dsh]\ncommand='custom'\n"
    config.write_text(original)
    with pytest.raises(ValueError):
        setup_mcp.install_offline(config, setup_mcp.registration(tmp_path))
    assert config.read_text() == original


def test_remove_old_fallback_preserve_surrounding_text(tmp_path):
    target = tmp_path / "AGENTS.md"
    target.write_text(
        "# Before\n"
        + setup_policy.HEADING
        + "\n同一复杂目标用 dsh_swarm 一次指定目标。插件未加载时用 ~/.local/bin/codex-dsh。\n# After\nKeep\n"
    )
    setup_policy.install(tmp_path)
    updated = target.read_text()
    assert "原生 MCP" in updated and "~/.local/bin" not in updated
    assert updated.startswith("# Before") and updated.endswith("# After\nKeep\n")
    setup_policy.install(tmp_path)
    assert target.read_text() == updated


def test_block_cli_before_dispatch(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "plugins/dsh")
    )
    import cli

    monkeypatch.setenv("CODEX_THREAD_ID", "example")
    monkeypatch.setattr(sys, "argv", ["codex-dsh", "swarm"])
    with pytest.raises(ValueError, match="native DSH MCP"):
        cli.main()


def test_upgrade_server_fingerprint_preserves_customizations(tmp_path):
    value = setup_mcp.registration(tmp_path)
    old = f'[mcp_servers.dsh]\ncommand="{value["command"]}"\nargs=["serve"]\nstartup_timeout_sec=20\ntool_timeout_sec=1140\n'
    assert setup_mcp.validate(old, value)
    path = tmp_path / "config.toml"
    path.write_text(old + "[mcp_servers.other]\ntool_timeout_sec=1140\n")
    setup_mcp.install_offline(path, value)
    servers = tomllib.loads(path.read_text())["mcp_servers"]
    assert servers["dsh"]["tool_timeout_sec"] == 2520
    assert servers["other"]["tool_timeout_sec"] == 1140
    assert setup_mcp.validate(old + 'env.CODEX_DSH_MCP_VERSION="0.6.0"\n', value)
    for setting in ('env.OTHER="custom"', "enabled=false"):
        with pytest.raises(ValueError):
            setup_mcp.validate(old + setting, value)


def test_named_teams_migration(tmp_path):
    target = tmp_path / "AGENTS.md"
    old = setup_policy.POLICY.replace(setup_policy.TEAM_GUIDANCE, "")
    target.write_text(setup_policy.HEADING + "\n\n" + old + "\n")
    setup_policy.install(tmp_path)
    setup_policy.install(tmp_path)
    assert target.read_text().count(setup_policy.TEAM_GUIDANCE) == 1
    assert "仅用原生 MCP" in target.read_text()


def test_tool_policy_upgrade_preserves_user_guidance(tmp_path):
    path = tmp_path / "AGENTS.md"
    path.write_text(
        setup_policy.HEADING + "\n" + setup_policy.VERSION_080 + "\n# Custom\nKeep\n"
    )
    setup_policy.install(tmp_path)
    setup_policy.install(tmp_path)
    updated = path.read_text()
    assert updated.count("structuredContent.result") == 1
    assert "仅用原生 MCP" in updated and updated.endswith("# Custom\nKeep\n")


def test_delegate_before_editing_upgrade(tmp_path):
    path = tmp_path / "AGENTS.md"
    path.write_text(
        "before\n"
        + setup_policy.HEADING
        + "\n\n"
        + setup_policy.VERSION_082
        + "\n\ncustom\n"
    )
    setup_policy.install(tmp_path)
    setup_policy.install(tmp_path)
    assert (
        path.read_text()
        == "before\n"
        + setup_policy.HEADING
        + "\n\n"
        + setup_policy.POLICY
        + "\n\ncustom\n"
    )
    assert "首次直接编辑" in setup_policy.POLICY


def test_upgrade_adds_independent_examples(tmp_path):
    path = tmp_path / "AGENTS.md"
    path.write_text(setup_policy.HEADING + "\n" + setup_policy.VERSION_090 + "\n")
    setup_policy.install(tmp_path)
    setup_policy.install(tmp_path)
    assert path.read_text().count("examples=[[") == 1


def test_upgrade_native_test_instructions(tmp_path):
    path = tmp_path / "AGENTS.md"
    path.write_text(setup_policy.HEADING + "\n" + setup_policy.VERSION_010 + "\n")
    setup_policy.install(tmp_path)
    setup_policy.install(tmp_path)
    assert path.read_text().count("Java/C") == 1
    assert "files 必须非空" in path.read_text()


def test_document_delegation_upgrade_preserves_additions(tmp_path):
    path = tmp_path / "AGENTS.md"
    path.write_text(
        "before\n"
        + setup_policy.HEADING
        + "\n\n"
        + setup_policy.VERSION_011
        + "\n\nlocal note\n"
    )
    setup_policy.install(tmp_path)
    updated = path.read_text()
    assert updated == (
        "before\n"
        + setup_policy.HEADING
        + "\n\n"
        + setup_policy.POLICY
        + "\n\nlocal note\n"
    )
    assert "获批的完整文件或章节" in updated and "合成样例" in updated
    setup_policy.install(tmp_path)
    assert path.read_text() == updated


def test_document_delegation_upgrade_without_team_guidance(tmp_path):
    path = tmp_path / "AGENTS.md"
    old = setup_policy.VERSION_011.replace(setup_policy.TEAM_GUIDANCE, "")
    path.write_text(setup_policy.HEADING + "\n" + old + "\ncustom\n")
    setup_policy.install(tmp_path)
    setup_policy.install(tmp_path)
    updated = path.read_text()
    assert updated == (setup_policy.HEADING + "\n" + setup_policy.POLICY + "\ncustom\n")


def test_offline_version_update(tmp_path):
    config = tmp_path / "config.toml"
    value = setup_mcp.registration(tmp_path)
    old = dict(value, env={"CODEX_DSH_MCP_VERSION": "0.11.3"})
    setup_mcp.install_offline(config, old)
    setup_mcp.install_offline(config, value)
    assert tomllib.loads(config.read_text())["mcp_servers"]["dsh"] == value
