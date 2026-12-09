"""Check timed reconnects with a racing caller and an idle peer closing the stream."""

import asyncio
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components/intercom_m3_poc"))
import endpoint


async def check_reconnect(auto_retry):
    room = uuid.uuid4()
    config = endpoint.EndpointConfig("localhost", 6054, room, "", "", "", "", "", 4)
    events = []
    started = asyncio.Event()
    fail = asyncio.Event()
    reconnected = asyncio.Event()
    attempts = 0
    retries = []

    async def idle():
        await asyncio.Future()

    async def reader():
        started.set()
        await fail.wait()
        if auto_retry:
            raise endpoint.EndpointPeerEof()
        raise endpoint.EndpointEnded("CLOCK_STALE")

    async def bootstrap(client, tasks):
        nonlocal attempts
        attempts += 1
        methods = (reader if attempts == 1 else idle, idle, idle)
        tasks.extend(asyncio.create_task(method()) for method in methods)

    def observe(event, room_id, client, error, **details):
        events.append((event, error, details))
        if event == "reconnected":
            reconnected.set()

    def reconnect(room_id, config):
        retries.append(asyncio.create_task(pool.open(room_id, config)))

    endpoint._bootstrap = bootstrap
    pool = endpoint.EndpointPool(source_handler=None, observer=observe,
                                 reconnect_idle=reconnect if auto_retry else None)
    await pool.open(str(room), config)
    await started.wait()
    fail.set()
    if auto_retry:
        await asyncio.wait_for(reconnected.wait(), 1)
        await asyncio.gather(*retries)
        assert len(retries) == 1
    else:
        await asyncio.sleep(0)
        assert pool.entries[str(room)][1][0].done()
        await asyncio.sleep(0)
        await pool.remove(str(room), preserve_outage=True)
        await pool.open(str(room), config)
    await pool.close()

    expected = "ENDPOINT_CLOSED" if auto_retry else "CLOCK_STALE"
    assert [event for event, _, _ in events] == ["connected", "disconnected", "reconnected"]
    assert str(events[1][1]) == events[1][2]["code"] == expected
    assert events[2][2]["code"] == expected
    assert events[2][2]["outage_ms"] >= 0
    assert attempts == 2


async def main():
    await check_reconnect(False)
    await check_reconnect(True)
    room = uuid.uuid4()
    config = endpoint.EndpointConfig("localhost", 6054, room, "", "", "", "", "", 4)
    events = []

    async def ready(client, tasks):
        client.clock.updated = asyncio.get_running_loop().time()
        tasks.append(asyncio.create_task(asyncio.Event().wait()))

    endpoint._bootstrap = ready
    pool = endpoint.EndpointPool(source_handler=None,
                                 observer=lambda event, _, client, error, **data: events.append((event, data)))
    before = await pool.open(str(room), config)
    async with pool.locks[str(room)]:
        try:
            await pool.reset_idle_connection(str(room), config)
        except endpoint.EndpointEnded as error:
            assert str(error) == "BUSY"
        else:
            raise AssertionError("manual reconnect interrupted an occupied room")
    assert not before.closed
    after = await pool.reset_idle_connection(str(room), config)
    assert before.closed and not after.closed and after is not before
    assert events[-2][0] == "disconnected" and events[-2][1]["code"] == "MANUAL_RECONNECT"
    assert events[-1][0] == "reconnected"
    await pool.close()
    print("PASS: timed idle reconnects and a manual reset that protects active rooms")


asyncio.run(main())
