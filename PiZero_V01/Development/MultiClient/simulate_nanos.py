# Internal test: plays many Nanos on the PC, each with a UDP and a TCP connection to the Pi.
# Start multi_server.py on the Pi first.
# Run on the PC: python simulate_nanos.py NUMBER [seconds] [Pi address] [packets per second]
import asyncio
import sys
import time

NUMBER = int(sys.argv[1])
SECONDS = float(sys.argv[2]) if len(sys.argv) > 2 else 15
PI = sys.argv[3] if len(sys.argv) > 3 else "10.12.194.1"
RATE = float(sys.argv[4]) if len(sys.argv) > 4 else 20


class UdpNano(asyncio.DatagramProtocol):
    def __init__(self):
        self.sent_at = {}
        self.round_trip = 0.0
        self.answers = 0

    def datagram_received(self, data, address):
        start = self.sent_at.pop(int(data), None)
        if start is not None:
            self.round_trip = (time.perf_counter() - start) * 1000
            self.answers += 1


async def udp_nano(end):
    transport, nano = await asyncio.get_running_loop().create_datagram_endpoint(UdpNano, remote_addr=(PI, 5005))
    number, due = 0, time.perf_counter()
    while due < end:
        number += 1
        nano.sent_at[number] = time.perf_counter()
        transport.sendto(f"{number},{number % 4096},{nano.round_trip:.2f}".encode())
        due += 1 / RATE
        await asyncio.sleep(max(0, due - time.perf_counter()))
    await asyncio.sleep(0.5)
    transport.close()
    return number, nano.answers


async def tcp_nano(end):
    reader, writer = await asyncio.wait_for(asyncio.open_connection(PI, 5006), 5)
    commands = 0
    while time.perf_counter() < end:
        try:
            line = await asyncio.wait_for(reader.readline(), max(0.01, end - time.perf_counter()))
        except asyncio.TimeoutError:
            break
        if not line:
            break
        commands += 1
        writer.write(b"1234\n" if line == b"read\n" else b"unknown command\n")
        await writer.drain()
    writer.close()
    return commands


async def main():
    end = time.perf_counter() + SECONDS
    results = await asyncio.gather(*[udp_nano(end) for _ in range(NUMBER)],
                                   *[tcp_nano(end) for _ in range(NUMBER)], return_exceptions=True)
    failed = [r for r in results if isinstance(r, BaseException)]
    udp = [r for r in results[:NUMBER] if not isinstance(r, BaseException)]
    tcp = [r for r in results[NUMBER:] if not isinstance(r, BaseException)]
    sent, answered = sum(r[0] for r in udp), sum(r[1] for r in udp)
    print(f"{NUMBER} simulated Nanos: {sent} UDP packets sent, {answered} answered; "
          f"{sum(tcp)} TCP commands answered by {len(tcp)} clients; {len(failed)} failed {failed[:2] or ''}")


asyncio.run(main())
