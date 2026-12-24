# Internal test: measures and logs the Wi-Fi link between the Pi's hotspot and a board that
# runs the WifiLab sketch. Reference results for the student experiments.
#
#   python wifi_lab.py delay              round trip over UDP and TCP for several packet sizes
#   python wifi_lab.py size               packet size against bandwidth, loss and overhead
#   python wifi_lab.py stream [BYTES_PER_S]   same data rate in small or large packets
#   python wifi_lab.py distance LABEL     signal strength, delay and loss at one place,
#                                         for example: distance 5m (added to distance.csv)
#   python wifi_lab.py all                delay, size and stream
#
# Results are printed and saved in ~/wifi_logs. For a full packet log, run at the same time:
#   sudo tcpdump -i wlan0 -s 100 -w ~/wifi_logs/capture.pcap
import csv
import socket
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

LOGS = Path.home() / "wifi_logs"
HEADERS = 14 + 20 + 8           # Ethernet + IP + UDP header bytes of every UDP packet


def listener(kind, port):
    sock = socket.socket(socket.AF_INET, kind)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if kind == socket.SOCK_DGRAM:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    sock.bind(("0.0.0.0", port))
    if kind == socket.SOCK_STREAM:
        sock.listen(1)
    return sock


def save(name, rows, add=False):
    LOGS.mkdir(exist_ok=True)
    path = LOGS / (name if add else f"{datetime.now():%Y%m%d_%H%M%S}_{name}")
    new = not (add and path.exists())
    with path.open("a", newline="") as file:
        writer = csv.DictWriter(file, rows[0].keys())
        if new:
            writer.writeheader()
        writer.writerows(rows)
    print(f"Saved {path}\n")


def show(rows):
    widths = {k: max(len(k), *(len(str(r[k])) for r in rows)) for k in rows[0]}
    print("  ".join(k.rjust(w) for k, w in widths.items()))
    for r in rows:
        print("  ".join(str(r[k]).rjust(w) for k, w in widths.items()))


def interface():
    """Received (packets, bytes) of the hotspot, counted by the Pi itself."""
    values = next(line for line in open("/proc/net/dev") if "wlan0" in line).split(":")[1].split()
    return int(values[1]), int(values[0])


def bitrate(ip):
    """The radio speeds the Pi reports for this board, to and from the board."""
    out = subprocess.run(["/usr/sbin/iw", "dev", "wlan0", "station", "dump"], capture_output=True, text=True).stdout
    mac = next((l.split()[3] for l in open("/proc/net/arp") if l.startswith(ip + " ")), None)
    speeds = {}
    for part in out.split("Station ")[1:]:
        if mac and part.startswith(mac):
            for line in part.splitlines():
                if "bitrate" in line:
                    speeds[line.split()[0]] = line.split(":")[1].split()[0]
    return speeds.get("tx", "?"), speeds.get("rx", "?")


class Board:
    def __init__(self):
        self.data = listener(socket.SOCK_DGRAM, 5011)
        self.stream = listener(socket.SOCK_STREAM, 5013)
        server = listener(socket.SOCK_STREAM, 5010)
        server.settimeout(60)
        print("Waiting for the board...")
        self.control, address = server.accept()
        self.ip = address[0]
        self.control.settimeout(15)
        self.control.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.answers = self.control.makefile("rb")
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.settimeout(0.5)
        self.name, rssi = self.ask("info")
        to_board, from_board = bitrate(self.ip)
        print(f"{self.name} at {self.ip}, signal {rssi} dBm, radio speed {to_board} / {from_board} Mbit/s\n")

    def ask(self, command):
        self.control.sendall(command.encode() + b"\n")
        answer = self.answers.readline()
        if not answer:
            raise ConnectionError("the board closed the connection")
        return answer.decode().split()

    def rssi(self):
        return int(self.ask("info")[1])

    def round_trips(self, protocol, size, count, pause=0.02):
        """Returns the delays in ms and the number of packets without an answer."""
        times, lost = [], 0
        for number in range(count):
            text = f"e{number}".encode().ljust(size, b"x")
            start = time.perf_counter()
            if protocol == "TCP":
                self.control.sendall(text[:-1] + b"\n")
                self.answers.readline()
            else:
                self.udp.sendto(text, (self.ip, 5012))
                try:
                    while self.udp.recv(2000) != text:
                        pass
                except socket.timeout:
                    lost += 1
                    continue
            times.append((time.perf_counter() - start) * 1000)
            time.sleep(pause)
        return times, lost

    def udp_burst(self, size, period_us, ms):
        """The board sends; returns counters of the board and of the Pi."""
        self.data.settimeout(0.01)
        try:
            while self.data.recv(2000):
                pass
        except socket.timeout:
            pass
        received, first, last, done = 0, None, None, threading.Event()
        packets, total = interface()
        self.data.settimeout(0.3)

        def receive():
            nonlocal received, first, last
            while True:
                try:
                    self.data.recv(2000)
                except socket.timeout:
                    if done.is_set():
                        return
                    continue
                last = time.perf_counter()
                first = first or last
                received += 1

        thread = threading.Thread(target=receive)
        thread.start()
        try:
            sent, failed, rssi = map(int, self.ask(f"udp {size} {period_us} {ms}"))
        finally:
            done.set()
            thread.join()
        packets_after, total_after = interface()
        seconds = (last - first) if received > 1 else ms / 1000
        return {"sent": sent, "failed": failed, "received": received, "rssi": rssi, "seconds": seconds,
                "wifi_bytes": total_after - total, "wifi_packets": packets_after - packets}

    def tcp_burst(self, size, ms):
        counted = [0, 0.0]

        def receive():
            connection, _ = self.stream.accept()
            start = time.perf_counter()
            while chunk := connection.recv(65536):
                counted[0] += len(chunk)
                counted[1] = time.perf_counter() - start
            connection.close()

        self.stream.settimeout(5)
        thread = threading.Thread(target=receive)
        thread.start()
        sent, rssi = map(int, self.ask(f"tcp {size} {ms}"))
        thread.join(10)
        return sent, counted[0], counted[1], rssi


def percentile(values, share):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * share))]


def delay(board):
    print("ROUND TRIP DELAY in ms, 200 packets for each line")
    rows = []
    for size in (16, 128, 512, 1400):
        for protocol in ("UDP", "TCP"):
            times, lost = board.round_trips(protocol, size, 200)
            rows.append({"protocol": protocol, "bytes": size, "median": round(statistics.median(times), 2),
                         "mean": round(statistics.mean(times), 2), "p95": round(percentile(times, 0.95), 2),
                         "max": round(max(times), 2), "lost": lost, "rssi": board.rssi()})
    show(rows)
    save("delay.csv", rows)


def size(board):
    print("PACKET SIZE, the board sends as fast as it can for 3 s")
    rows = []
    for bytes_ in (8, 32, 128, 512, 1024, 1460):
        r = board.udp_burst(bytes_, 0, 3000)
        rows.append({"protocol": "UDP", "bytes": bytes_, "packets/s": round(r["received"] / r["seconds"]),
                     "kB/s": round(r["received"] * bytes_ / r["seconds"] / 1000, 1),
                     "lost %": round(100 * (1 - r["received"] / max(r["sent"], 1)), 2), "refused": r["failed"],
                     "headers %": round(100 * HEADERS / (HEADERS + bytes_), 1), "rssi": r["rssi"]})
    for bytes_ in (8, 32, 128, 512, 1460):
        sent, received, seconds, rssi = board.tcp_burst(bytes_, 3000)
        rows.append({"protocol": "TCP", "bytes": bytes_, "packets/s": "-",
                     "kB/s": round(received / max(seconds, 0.001) / 1000, 1),
                     "lost %": round(100 * (1 - received / max(sent, 1)), 2), "refused": "-",
                     "headers %": "-", "rssi": rssi})
    show(rows)
    save("size.csv", rows)


def stream(board, rate=10000):
    print(f"SAME DATA, DIFFERENT PACKETS: {rate / 1000:g} kB/s of sensor data for 5 s")
    rows = []
    for bytes_ in (10, 50, 100, 500, 1000):
        r = board.udp_burst(bytes_, round(1e6 * bytes_ / rate), 5000)
        rows.append({"bytes": bytes_, "packets/s": round(r["received"] / r["seconds"], 1),
                     "data kB/s": round(r["received"] * bytes_ / r["seconds"] / 1000, 2),
                     "on Wi-Fi kB/s": round(r["wifi_bytes"] / r["seconds"] / 1000, 2),
                     "lost": r["sent"] - r["received"], "waiting ms": round(1000 * bytes_ / rate, 1),
                     "rssi": r["rssi"]})
    show(rows)
    print("waiting ms: how long the first value waits until its packet is full")
    save("stream.csv", rows)


def distance(board, label):
    print(f"PLACE: {label}")
    signals = []
    for _ in range(20):
        signals.append(board.rssi())
        time.sleep(0.1)
    times, lost = board.round_trips("UDP", 64, 200)
    r = board.udp_burst(1024, 0, 3000)
    to_board, from_board = bitrate(board.ip)
    rows = [{"time": f"{datetime.now():%Y-%m-%d %H:%M:%S}", "place": label, "board": board.name,
             "rssi": round(statistics.mean(signals), 1), "rssi min": min(signals), "rssi max": max(signals),
             "delay median": round(statistics.median(times), 2) if times else "-",
             "delay p95": round(percentile(times, 0.95), 2) if times else "-", "lost of 200": lost,
             "kB/s": round(r["received"] * 1024 / r["seconds"] / 1000, 1),
             "radio Mbit/s": f"{to_board}/{from_board}"}]
    show(rows)
    save("distance.csv", rows, add=True)


if len(sys.argv) < 2 or sys.argv[1] not in ("delay", "size", "stream", "distance", "all"):
    sys.exit("Usage: python wifi_lab.py delay | size | stream [BYTES_PER_S] | distance LABEL | all")
what = sys.argv[1]
if what == "distance" and len(sys.argv) < 3:
    sys.exit("Give the place a name, for example: python wifi_lab.py distance 5m")
board = Board()
if what in ("delay", "all"):
    delay(board)
if what in ("size", "all"):
    size(board)
if what in ("stream", "all"):
    stream(board, int(sys.argv[2]) if what == "stream" and len(sys.argv) > 2 else 10000)
if what == "distance":
    distance(board, sys.argv[2])
