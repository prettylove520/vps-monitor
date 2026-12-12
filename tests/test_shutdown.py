import asyncio
import time

import httpx
import uvicorn

from vpswatch.api.app import create_app
from vpswatch.cli import server_config
from vpswatch.security import hash_password


async def test_stops_promptly_while_the_page_holds_a_live_stream_open(services):
    """A browser tab keeps /api/stream open; stopping the service must not wait for it (systemd gives 90 s)."""
    services.repo.set_setting("admin_password", hash_password("pw-for-shutdown-test"))
    services.background = True  # run the scheduler, outbox and order loops too: they must stop with the server
    config = server_config(create_app(services), "127.0.0.1", 0)
    config.timeout_graceful_shutdown = 2  # production uses a few seconds; keep the test quick
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    async with httpx.AsyncClient() as client:
        login = await client.post(f"{base}/api/login", json={"password": "pw-for-shutdown-test"})
        assert login.status_code == 200
        async with client.stream("GET", f"{base}/api/stream", timeout=30) as stream:
            assert stream.status_code == 200
            lines = stream.aiter_lines()  # keep the iterator: dropping it would close the stream
            assert await lines.__anext__() == "retry: 3000"
            began = time.monotonic()
            server.should_exit = True
            await asyncio.wait_for(task, timeout=15)
            took = time.monotonic() - began
    assert took < 8, f"shutdown took {took:.1f}s"
