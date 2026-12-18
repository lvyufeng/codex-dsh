"""DSH ACP v1 client. Exclusive stdio leases with a separate session for each task."""

import asyncio
import json
import hashlib
from pathlib import Path
import os
import signal
import re
import time

from brief import clean
from reasoning import EFFORT


class ProtocolError(Exception):
    pass


def rpc_failure(method, error):
    # Only return fixed categories. Provider error data may echo user input.
    body = json.dumps(error, ensure_ascii=False).lower()
    patterns = [
        ("rate-limit", r"\b429\b|rate.limit|too many requests"),
        ("timeout", r"timed? ?out|timeout"),
        ("context-limit", r"context (length|window)|too many input tokens"),
        ("output-limit", r"max[_ ]?(output[_ ]?)?tokens"),
        ("upstream", r"\b50[0234]\b|service unavailable"),
        ("transport", r"connection (reset|closed)|disconnected"),
    ]
    for category, pattern in patterns:
        if re.search(pattern, body):
            return method + " failed (" + category + ")"
    return method + " failed"


class Client:
    def __init__(self, process, root):
        self.process = process
        self.root = root
        self.seq = 0
        self.caps = None
        self.session = None
        self.message_id = None
        self.text = ""
        self.tools = 0

    async def send(self, **fields):
        self.process.stdin.write(
            (json.dumps({"jsonrpc": "2.0", **fields}) + "\n").encode()
        )
        await self.process.stdin.drain()

    async def call(self, method, **params):
        self.seq += 1
        await self.send(id=self.seq, method=method, params=params)
        while True:
            line = await self.process.stdout.readline()
            if not line:
                raise ProtocolError("acp-disconnected")
            msg = json.loads(line)
            if "method" not in msg:
                if msg.get("id") != self.seq:
                    raise ProtocolError("acp-unexpected-response")
                if "error" in msg:
                    raise ProtocolError(rpc_failure(method, msg["error"]))
                return msg["result"]
            if "id" in msg:
                if msg["method"] == "session/request_permission":
                    await self.send(
                        id=msg["id"], result={"outcome": {"outcome": "cancelled"}}
                    )
                else:
                    await self.send(
                        id=msg["id"],
                        error={"code": -32601, "message": "Unsupported method"},
                    )
                continue
            if msg["method"] != "session/update":
                continue
            event = msg["params"]
            if event.get("sessionId") != self.session or method != "session/prompt":
                continue
            update = event["update"]
            kind = update["sessionUpdate"]
            if kind in ("tool_call", "tool_call_update") or (
                kind in ("agent_message_chunk", "agent_thought_chunk")
                and update.get("content", {}).get("text")
            ):
                self.activity = time.monotonic()
            if kind == "config_option_update":
                for option in update.get("configOptions", []):
                    if (
                        option.get("id") == "reasoning_effort"
                        and option.get("currentValue") != EFFORT
                    ):
                        self.effort = None
                        raise ProtocolError("max-changed")
            if (
                kind == "agent_message_chunk"
                and update["content"].get("type") == "text"
            ):
                if self.message_id != update.get("messageId"):
                    self.text = ""
                    self.message_id = update.get("messageId")
                self.text = (self.text + update["content"]["text"])[:400]
            elif kind == "tool_call":
                self.tools += 1
                path = self.root / "progress.tmp"
                path.write_text(json.dumps(dict(steps=self.tools)))
                path.replace(self.root / "progress.json")

    async def prompt(self, req):
        self.session = None
        self.effort = None
        self.text = ""
        self.message_id = None
        self.tools = 0
        if self.caps is None:
            init = await self.call(
                "initialize", protocolVersion=1, clientCapabilities={}
            )
            self.caps = init.get("agentCapabilities", {}).get("sessionCapabilities", {})
            if init["protocolVersion"] != 1 or "close" not in self.caps:
                raise ProtocolError("acp-incompatible")
        caps = self.caps
        args = dict(cwd=str((self.root / "work").resolve()), mcpServers=[])
        if req["session"]:
            if "resume" not in caps:
                raise ProtocolError("resume unavailable")
            self.session = req["session"]
            result = await self.call("session/resume", sessionId=self.session, **args)
        else:
            result = await self.call("session/new", **args)
            self.session = result["sessionId"]
        if not self.session or result.get("sessionId", self.session) != self.session:
            raise ProtocolError("session-mismatch")

        def check_options(result):
            options = {o["id"]: o for o in result.get("configOptions", [])}
            if json.loads(options.get("model", {}).get("currentValue") or "null") != [
                "octopus",
                req["model"],
            ]:
                raise ProtocolError("route-mismatch")
            effort = options.get("reasoning_effort", {})
            if EFFORT not in [opt.get("value") for opt in effort.get("options", [])]:
                raise ProtocolError("max-unavailable")
            return effort.get("currentValue")

        if check_options(result) != EFFORT:
            result = await self.call(
                "session/set_config_option",
                sessionId=self.session,
                configId="reasoning_effort",
                value=EFFORT,
            )
            if check_options(result) != EFFORT:
                raise ProtocolError("max-not-applied")
        self.effort = EFFORT
        self.in_prompt = True
        reply = await self.call(
            "session/prompt",
            sessionId=self.session,
            prompt=[{"type": "text", "text": req["task"]}],
        )
        self.in_prompt = False
        reason = reply["stopReason"]
        await self.call("session/close", sessionId=self.session)
        return {"end_turn": "completed", "max_tokens": "max-tokens"}.get(reason, reason)


async def connect(root, req):
    process = await asyncio.create_subprocess_exec(
        req["cli"],
        "acp",
        "--patch",
        req["patch"],
        cwd=root / "work",
        env={
            **os.environ,
            "DSH_PERMISSION_MODE": "read-only"
            if req["textOnly"]
            else "workspace-write",
        },
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
        limit=8 * 1024 * 1024,
    )
    return Client(process, root)


async def close(client):
    process = client.process
    process.stdin.close()
    try:
        await asyncio.wait_for(process.communicate(), timeout=3)
        return True
    except asyncio.TimeoutError:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.communicate()
        return False


async def turn(client, root, req, started):
    client.root = root
    client.activity = started
    client.in_prompt = False
    client.session = client.effort = None
    kind = None
    resumable = False
    task = asyncio.create_task(client.prompt(req))
    reason = "acp-error"
    try:
        while not task.done():
            now = time.monotonic()
            remaining = started + req["timeout"] - now
            idle = client.activity + req.get("idle_timeout", 600) - now
            cancelled = (root / "cancel").exists()
            if cancelled or min(remaining, idle) <= 0:
                reason = "cancelled" if cancelled else "timeout"
                if not cancelled:
                    kind = "hard" if remaining <= 0 else "idle"
                active = client.in_prompt
                if client.session:
                    await asyncio.wait_for(
                        client.send(
                            method="session/cancel",
                            params={"sessionId": client.session},
                        ),
                        timeout=1,
                    )
                    await asyncio.wait([task], timeout=2)
                    resumable = bool(
                        kind
                        and active
                        and client.effort == EFFORT
                        and "resume" in (client.caps or {})
                        and task.done()
                        and not task.cancelled()
                        and task.exception() is None
                        and task.result() in ("cancelled", "canceled")
                    )
                break
            await asyncio.wait([task], timeout=min(0.2, remaining, idle))
        else:
            reason = task.result()
    except ProtocolError as exc:
        reason = str(exc)
    except (KeyError, ValueError, TypeError, OSError):
        pass
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    # ACP usage_update is context occupancy, not a billable token measurement.
    return dict(
        model=req["model"],
        backend="acp",
        code=0 if reason == "completed" else 124 if reason == "timeout" else 1,
        reason=reason,
        session=client.session,
        summary=clean(client.text, 400) if reason == "completed" else "",
        seconds=round(time.monotonic() - started, 2),
        tools=client.tools,
        steps=0,
        missing=1,
        usage={},
        partial=True,
        cleanup=True,
        resumed=bool(req["session"]),
        effort=client.effort,
        **({"timeout_kind": kind, "safe_resume": resumable} if kind else {}),
    )


def stopped(req, reason):
    return dict(
        model=req["model"],
        backend="acp",
        code=124 if reason == "timeout" else 1,
        reason=reason,
        usage={},
        partial=True,
        steps=0,
        missing=1,
        seconds=0,
        cleanup=True,
    )


class Pool:
    """Bounded to one MCP host. No client ever serves concurrent prompts."""

    def __init__(self, size=4, ttl=300):
        self.size = size
        self.active = 0
        self.capacity = asyncio.Semaphore(size)
        self.idle = {}
        self.ttl = ttl
        self.retiring = set()

    def expire(self, client):
        if self.idle.pop(client, None):
            task = asyncio.create_task(close(client))
            self.retiring.add(task)
            task.add_done_callback(self.retiring.discard)

    async def shutdown(self):
        for client in list(self.idle):
            self.idle[client][1].cancel()
            self.expire(client)
        await asyncio.gather(*self.retiring, return_exceptions=True)

    async def dispatch(self, root, req):
        queued = time.monotonic()
        while True:
            if (root / "cancel").exists():
                return stopped(req, "cancelled")
            left = queued + req.get("queue_timeout", 600) - time.monotonic()
            if left <= 0:
                return dict(
                    stopped(req, "queue-timeout"),
                    queue_seconds=round(time.monotonic() - queued, 2),
                )
            try:
                await asyncio.wait_for(self.capacity.acquire(), timeout=min(left, 0.2))
                break
            except asyncio.TimeoutError:
                continue
        started = time.monotonic()
        self.active += 1
        client = None
        row = None
        try:
            # File tools depend on a stable working directory. Text-only sessions
            # have no filesystem tools and can share a process across directories.
            files = (root / "task.json").exists() or (root / "inspect.json").exists()
            key = (
                req["cli"],
                req["model"],
                req["textOnly"],
                hashlib.sha256(Path(req["patch"]).read_bytes()).digest(),
                (root / "work").resolve() if files else None,
            )
            for candidate, (identity, timer) in list(self.idle.items()):
                if candidate.process.returncode is not None:
                    timer.cancel()
                    self.expire(candidate)
                elif identity == key:
                    timer.cancel()
                    del self.idle[candidate]
                    client = candidate
                    break
            reused = client is not None
            if client is None:
                if len(self.idle) + self.active > self.size:
                    oldest = next(iter(self.idle))
                    self.idle.pop(oldest)[1].cancel()
                    await close(oldest)
                try:
                    client = await asyncio.wait_for(
                        connect(root, req),
                        min(req["timeout"], req.get("idle_timeout", 600)),
                    )
                except asyncio.TimeoutError:
                    return dict(stopped(req, "timeout"), timeout_kind="connect")
            if (root / "cancel").exists():
                return stopped(req, "cancelled")
            row = await turn(client, root, req, started)
            row["queue_seconds"] = round(started - queued, 2)
            row["pool_hit"] = reused
            if (
                self.ttl
                and row["reason"] in {"completed", "max-tokens"}
                and client.process.returncode is None
            ):
                timer = asyncio.get_running_loop().call_later(
                    self.ttl, self.expire, client
                )
                self.idle[client] = (key, timer)
                client = None
            return row
        finally:
            self.active -= 1
            try:
                if client is not None and not await close(client) and row:
                    row.update(cleanup=False, safe_resume=False)
                    if not row["code"]:
                        row.update(code=1, reason="acp-cleanup")
            finally:
                self.capacity.release()


def dispatch_acp(root, req):
    from pool_bridge import channels, request

    if channels:
        return request(root, req)
    return asyncio.run(Pool(ttl=0).dispatch(root, req))
