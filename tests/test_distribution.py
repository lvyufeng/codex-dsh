"""Protect paths used by a clean checkout and a local plugin installation."""

import json
from pathlib import Path
import re
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_marketplace_and_plugin_layout():
    marketplace = json.loads((ROOT / ".agents/plugins/marketplace.json").read_text())
    entry = next(p for p in marketplace["plugins"] if p["name"] == "dsh")
    plugin = ROOT / entry["source"]["path"]
    manifest = json.loads((plugin / ".codex-plugin/plugin.json").read_text())
    assert (plugin / manifest["skills"] / "delegate/SKILL.md").is_file()
    servers = json.loads((plugin / manifest["mcpServers"]).read_text())
    assert "dsh" in servers["mcpServers"]
    assert not list(plugin.glob("test_*.py"))
    assert (plugin / "vendor/LICENSE").is_file()


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "README_zh.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
        "docs/installation.md",
        "docs/usage.md",
    ],
)
def test_local_documentation_links(path):
    page = ROOT / path
    for link in re.findall(r"\]\(([^)]+)\)", page.read_text()):
        target = link.split("#", 1)[0]
        if target and "://" not in target:
            assert (page.parent / target).exists(), link


def test_install_paths():
    installer = (ROOT / "install.sh").read_text()
    for script in ("setup_policy.py", "setup_mcp.py"):
        assert f"scripts/{script}" in installer
        assert (ROOT / "scripts" / script).is_file()
    for name in ("install.sh", "plugins/dsh/launcher.sh"):
        subprocess.run(["sh", "-n", ROOT / name], check=True)


def test_compact_schema_preserves_validation():
    from tool_schema import compact

    schema = dict(
        type="object",
        title="Request",
        required=["name"],
        properties=dict(
            name=dict(title="Name", type="string"),
            mode=dict(type="string", enum=["a", "b"], default="a"),
            nullable=dict(anyOf=[{"type": "string"}, {"type": "null"}], default=None),
        ),
        additionalProperties=False,
    )
    slim = compact(schema)
    assert (
        slim["required"] == schema["required"] and slim["additionalProperties"] is False
    )
    assert slim["properties"]["mode"] == schema["properties"]["mode"]
    assert (
        slim["properties"]["nullable"]["anyOf"]
        == schema["properties"]["nullable"]["anyOf"]
    )
    assert slim["properties"]["name"] == {"type": "string"} and "title" in schema
