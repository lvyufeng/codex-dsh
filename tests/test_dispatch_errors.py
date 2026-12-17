import json
import asyncio
import pytest
import controller
from dispatch_errors import failure_packet


def test_allowlisted_diagnostics(tmp_path):
    raw = "sensitive source"
    assert raw not in failure_packet({}, ValueError(raw))
    assert "unknown" in failure_packet({}, RuntimeError("unconfirmed"))
    assert "inspect needs files" in failure_packet(
        {"mode": "inspect", "files": []}, ValueError("missing")
    )
    with pytest.raises(ValueError, match="test source path"):
        controller.prepare_request(
            "fix", workspace=str(tmp_path), files=["x.c"], test="gcc x.c"
        )
    (tmp_path / "a.c").touch()
    req, _ = controller.prepare_request(
        "inspect", workspace=str(tmp_path), mode="inspect", context=["a.c"]
    )
    assert req["case"]["files"] == ["a.c"]


def test_structured_validation_errors():
    pytest.importorskip("mcp.server.mcpserver")
    from server import CompactServer

    host = CompactServer("tests")
    host.tool()(controller.dsh_submit)
    for args in (
        {"mode": "inspect", "files": []},
        {"mode": "bad"},
        {"test": "python -m unittest"},
    ):
        r = asyncio.run(
            host.call_tool("dsh_submit", dict(task="private request", **args))
        )
        packet = r.structured_content["result"]
        assert json.loads(packet)["status"] == "invalid"
        assert "private request" not in packet
