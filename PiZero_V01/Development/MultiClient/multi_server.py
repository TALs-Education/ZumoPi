# Internal test: one Pi serves many Nanos over UDP and TCP at the same time.
# Uses the same messages and ports as the UdpSensor and TcpCommand examples.
#   UDP 5005: receives "number,value,round trip" and answers with the number
#   TCP 5006: sends "read" to every client once per second and measures the answer time
# Run on the Pi: python multi_server.py [seconds]      Stop: Ctrl+C
import socket
import statistics
import sys
import threading
import time

UDP_PORT, TCP_PORT = 5005, 5006
SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 0        # 0 = until Ctrl+C

udp_clients = {}        # address -> counters
tcp_clients = {}        # address -> counters
lock = threading.Lock()
stopping = threading.Event()


def serve_udp(sock):
    while not stopping.is_set():
        try:
            data, address = sock.recvfrom(100)
            number, _, round_trip = data.decode().split(",")
            number, round_trip = int(number), float(round_trip)
        except socket.timeout:
            continue
        except ValueError:
            continue
        sock.sendto(str(number).encode(), address)
        now = time.monotonic()
        with lock:
            c = udp_clients.setdefault(address, {"first": now, "count": 0, "lost": 0, "last": number, "delays": []})
            if number > c["last"]:
                c["lost"] += number - c["last"] - 1
            elif number < c["last"]:        # the Nano restarted
                c["restarts"] = c.get("restarts", 0) + 1
            c["last"], c["time"] = number, now
            c["count"] += 1
            if round_trip > 0:
                c["delays"].append(round_trip)


def serve_tcp_client(connection, address):
    c = {"count": 0, "errors": 0, "delays": [], "state": "connected"}
    with lock:
        tcp_clients[address] = c
    connection.settimeout(3)
    answers = connection.makefile("r")
    try:
        while not stopping.wait(1):
            start = time.perf_counter()
            connection.sendall(b"read\n")
            answer = answers.readline().strip()
            if not answer:
                raise ConnectionError("closed by the client")
            c["delays"].append((time.perf_counter() - start) * 1000)
            c["count"] += 1
            if not answer.isdigit():
                c["errors"] += 1
    except OSError as error:
        c["state"] = f"lost: {error}"
    finally:
        connection.close()


def accept_tcp(server):
    while not stopping.is_set():
        try:
            connection, address = server.accept()
        except socket.timeout:
            continue
        threading.Thread(target=serve_tcp_client, args=(connection, address), daemon=True).start()


def delays(values):
    if not values:
        return "no delay measured"
    ordered = sorted(values)
    return (f"delay ms: median {statistics.median(ordered):.1f}, "
            f"95%: {ordered[int(len(ordered) * 0.95) - 1 if len(ordered) > 1 else 0]:.1f}, max {ordered[-1]:.1f}")


def report():
    with lock:
        for (ip, port), c in sorted(udp_clients.items()):
            seconds = max(c.get("time", 0) - c["first"], 0.001)
            total = c["count"] + c["lost"]
            print(f"UDP {ip}:{port}  {(c['count'] - 1) / seconds:6.1f} packets/s  lost {c['lost']} of {total} "
                  f"({100 * c['lost'] / total:.2f}%)  {delays(c['delays'])}"
                  + (f"  restarts {c['restarts']}" if "restarts" in c else ""))
        for (ip, port), c in sorted(tcp_clients.items()):
            print(f"TCP {ip}:{port}  {c['count']} answers, {c['errors']} wrong  {delays(c['delays'])}  {c['state']}")
        print(f"TOTAL  UDP clients {len(udp_clients)}, TCP clients {len(tcp_clients)}")


udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
udp.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 18)
udp.bind(("0.0.0.0", UDP_PORT))
udp.settimeout(0.5)
tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
tcp.bind(("0.0.0.0", TCP_PORT))
tcp.listen(50)
tcp.settimeout(0.5)
threading.Thread(target=serve_udp, args=(udp,), daemon=True).start()
threading.Thread(target=accept_tcp, args=(tcp,), daemon=True).start()
print(f"Serving UDP {UDP_PORT} and TCP {TCP_PORT}...", flush=True)
try:
    time.sleep(SECONDS or 1e9)
except KeyboardInterrupt:
    pass
report()
stopping.set()
cpu = time.process_time()
print(f"Processor time used by this program: {cpu:.1f} s")
