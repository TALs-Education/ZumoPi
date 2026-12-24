# Tests the Pi side of the UDP and TCP examples with a simulated Nano on the same computer.
# Run in the folder that holds UdpSensor.py and TcpCommand.py: python test_wifi_examples.py
import signal
import socket
import subprocess
import sys
import time

failed = 0


def check(name, passed, output=""):
    global failed
    print(("PASS " if passed else "FAIL ") + name)
    if not passed:
        failed += 1
        print(output)


def start(script):
    return subprocess.Popen([sys.executable, "-u", script], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def stop(program):
    program.send_signal(signal.SIGINT)
    return program.communicate(timeout=5)[0]


# UDP: 20 packets per second for 3 s, every 10th packet is left out, one is not valid
program = start("UdpSensor.py")
time.sleep(1)
nano = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
nano.settimeout(1)
nano.sendto(b"hello", ("127.0.0.1", 5005))
answers = 0
for number in range(1, 61):
    if number % 10:
        nano.sendto(f"{number},2048,1.23".encode(), ("127.0.0.1", 5005))
        answers += nano.recv(16) == str(number).encode()
    time.sleep(0.05)
time.sleep(2.5)
output = stop(program)
check("UDP: every packet is answered", answers == 54, str(answers))
check("UDP: shows rate, value and delay", "packets/s" in output and "2048" in output and "1.23 ms" in output, output)
lost = sum(int(line.split("lost: ")[1].split()[0]) for line in output.splitlines() if "lost: " in line)
check("UDP: counts lost packets", 4 <= lost <= 5, output)
check("UDP: reports a wrong packet", "Unknown packet" in output, output)
check("UDP: reports silence", "No packets" in output, output)
check("UDP: stops cleanly", "Stopped" in output and "Traceback" not in output, output)

# TCP: commands and answers, a lost connection, then a new one
program = start("TcpCommand.py")
time.sleep(1)


def send(command, answer):
    program.stdin.write(command + "\n")
    program.stdin.flush()
    text = connection.recv(100)
    connection.sendall(answer)
    time.sleep(0.2)
    return text


connection = socket.create_connection(("127.0.0.1", 5006), timeout=5)
check("TCP: sends a command", send("led on", b"ok\n") == b"led on\n")
check("TCP: sends another command", send("read", b"1234\n") == b"read\n")
connection.close()
program.stdin.write("read\n")
program.stdin.flush()
time.sleep(0.5)
connection = socket.create_connection(("127.0.0.1", 5006), timeout=5)
check("TCP: works after a new connection", send("led off", b"ok\n") == b"led off\n")
output = stop(program)
connection.close()
check("TCP: shows the answers", "ok " in output and "1234 " in output, output)
check("TCP: reports the lost connection", "Connection lost" in output, output)
check("TCP: stops cleanly", "Stopped" in output and "Traceback" not in output, output)
sys.exit(failed > 0)
