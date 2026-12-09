"""Exercise the idle reader and call-admission gate around a stale clock."""

import asyncio
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components/intercom_m3_poc"))
import endpoint as ep


async def main():
    loop = asyncio.get_running_loop()
    config = ep.EndpointConfig("localhost", 6054, uuid.uuid4(), "", "", "", "", "", 4)
    client = ep.EndpointClient(config, ep.ZERO16, 0, "speaker_only")
    stale_sample = client.clock.updated = loop.time() - 4.7
    recovered = []
    client.idle_clock_recovered = lambda gap, rejected: recovered.append((gap, rejected))

    frames = asyncio.Queue()
    reader_waiting = asyncio.Event()

    async def read_raw():
        reader_waiting.set()
        return await frames.get()

    def frame(kind, sequence, tail):
        return (kind, ep.ENVELOPE.pack(client.connection, client.boot, sequence, ep.ZERO16, 0) + tail)

    def pong(sequence, roundtrip_ms):
        now = int(loop.time() * 1_000_000)
        sent = now - roundtrip_ms * 1000
        peer = (now + sent) // 2
        client.clock.pending[sequence] = sent
        return frame(5, sequence, ep.PONG.pack(sequence, sent, peer, peer))

    async def feed(packet):
        reader_waiting.clear()
        frames.put_nowait(packet)
        await asyncio.wait_for(reader_waiting.wait(), 1)

    client._read_raw = read_raw
    reader = asyncio.create_task(client.reader_loop())
    try:
        await reader_waiting.wait()
        report = int(loop.time() * 1_000_000)
        await feed(frame(12, 0, ep.STATUS.pack(0, 0, 0x20, 0, 0, 0, 0, 0, report, 0)))
        assert client.idle_clock_recovering(loop.time())
        assert client.status_health == 0 and client.last_status_received == 0
        await feed(pong(1, 280))
        assert client.clock.updated == stale_sample
        client.last_idle_status = 0
        assert client.idle_clock_recovering(loop.time()), "matched PONG proves the idle transport is alive"

        # A live transport alone cannot admit a call.
        try:
            await ep._wait_for_clock(client, [reader], .02, "CLOCK_STALE")
        except ep.EndpointEnded as error:
            assert str(error) == "CLOCK_STALE"
        else:
            raise AssertionError("stale clock allowed admission")

        await feed(pong(2, 20))
        await ep._wait_for_clock(client, [reader], .02, "CLOCK_STALE")
        assert len(recovered) == 1 and recovered[0][0] >= 4700 and recovered[0][1] == 1
        assert client.clock.fresh(loop.time()) and not reader.done()
    finally:
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)

    # A silent idle peer and a stale active call still expire.
    for clock_age, status_age, pong_age in ((3.2, 2.1, 2.1), (4.7, .1, .1)):
        client.clock.updated = loop.time() - clock_age
        client.last_idle_status = loop.time() - status_age
        client.clock.last_pong = loop.time() - pong_age
        if clock_age == 4.7:
            client.bind(b"c" * 16, 1, "speaker_only", 0, None, "drop_in")
        try:
            await asyncio.wait_for(client.pinger_loop(), .1)
        except ep.EndpointEnded as error:
            assert str(error) == "CLOCK_STALE"
        else:
            raise AssertionError("idle recovery outlived its deadline")
    print("PASS: idle status and a rejected sample preserve transport; fresh clock required for admission")


asyncio.run(main())
