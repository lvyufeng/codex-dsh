"""Private inherited socket pairs link detached jobs to the MCP-owned ACP pool."""

import asyncio
from contextlib import contextmanager, asynccontextmanager
import json
import os
from pathlib import Path
import queue
import socket

from acp_worker import Pool, stopped

pool = None
tasks = set()
channels = None
if os.environ.get("DSH_POOL_FDS"):
    channels = queue.SimpleQueue()
    for fd in os.environ.pop("DSH_POOL_FDS").split(","):
        stream = socket.socket(fileno=int(fd))
        stream.set_inheritable(False)
        channels.put(stream)


def request(root, req):
    channel = channels.get()
    try:
        channel.settimeout(req["timeout"] + req.get("queue_timeout", 600) + 15)
        channel.sendall((json.dumps([str(root), req]) + "\n").encode())
        with channel.makefile("rb") as f:
            return json.loads(f.readline(65536))
    except (OSError, ValueError):
        # The prompt might already have run. Never replay a lost request.
        return stopped(req, "pool-disconnected")
    finally:
        channels.put(channel)


async def serve(channel):
    reader, writer = await asyncio.open_connection(sock=channel, limit=256 * 1024)
    try:
        while line := await reader.readline():
            root, req = json.loads(line)
            try:
                row = await pool.dispatch(Path(root), req)
            except Exception:
                row = stopped(req, "pool-error")
            writer.write((json.dumps(row) + "\n").encode())
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()


@contextmanager
def attach(count):
    if pool is None:
        yield {}
        return
    ends = []
    try:
        for _ in range(count):
            parent, child = socket.socketpair()
            ends.append(child)
            task = asyncio.create_task(serve(parent))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        fds = tuple(s.fileno() for s in ends)
        yield dict(
            pass_fds=fds, env={**os.environ, "DSH_POOL_FDS": ",".join(map(str, fds))}
        )
    finally:
        for child in ends:
            child.close()


@asynccontextmanager
async def lifespan(server):
    global pool
    pool = Pool()
    try:
        yield {}
    finally:
        for task in list(tasks):
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await pool.shutdown()
        pool = None
